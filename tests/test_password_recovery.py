# NKCHAIN FILE SUMMARY
# Purpose: Password recovery, approval, throttling and login-lockout integration tests.
# Why this file matters: verifies secrets remain private, reset tokens are single-use and lockout state is isolated from ledger availability.
"""Password recovery and authentication throttling regression tests."""
from datetime import datetime, timedelta, timezone
import hashlib
from app.core.security import hash_password, create_access_token
from app.main import app
from app.models import User
from app.models.password_reset import PasswordResetRequest
from app.models.audit import AuditLog
from app.core.security import get_current_user

PHRASE = "correct horse battery staple with extra words"


def provision_registration_admin(db, username="registration_bootstrap_admin"):
    """Create the verified operator identity required before customer signup tests."""
    from scripts.provision_admin import provision_admin
    provision_admin(db, username, "bootstrap-password-123")
    db.commit()

def test_login_failures_do_not_lock_user_globally(client, db):
    from fastapi.testclient import TestClient

    user = User(username="lockout_customer", password_hash=hash_password("correct-password-123"))
    db.add(user); db.commit(); db.refresh(user)
    attacker = TestClient(app, client=("203.0.113.20", 41000))
    legitimate = TestClient(app, client=("203.0.113.21", 41000))
    try:
        for _ in range(4):
            response = attacker.post("/auth/login", json={
                "username": user.username, "password": "wrong-password-123"
            })
            assert response.status_code in (401, 429)
            assert response.json()["detail"] == "Invalid username or password"
        db.refresh(user)
        assert user.locked_until is None
        assert user.failed_login_attempts == 0
        accepted = legitimate.post("/auth/login", json={
            "username": user.username, "password": "correct-password-123"
        })
        assert accepted.status_code == 200
    finally:
        attacker.close()
        legitimate.close()
def test_registration_persists_only_hashed_recovery_phrase(client, db):
    provision_registration_admin(db)
    response = client.post("/auth/register", json={"username":"phrase_signup",
        "password":"correct-password-123", "reset_phrase":PHRASE,
        "reset_phrase_confirmation":PHRASE})
    assert response.status_code == 201
    user = db.query(User).filter_by(username="phrase_signup").one()
    assert user.reset_phrase_hash
    assert user.reset_phrase_hash != PHRASE

def test_recovery_phrase_minimum_is_ten_characters_for_registration_and_updates(client, db, auth_headers):
    short_phrase = "123456789"
    valid_phrase = "1234567890"

    rejected = client.post("/auth/register", json={
        "username": "short_phrase_signup",
        "password": "correct-password-123",
        "reset_phrase": short_phrase,
        "reset_phrase_confirmation": short_phrase,
    })
    assert rejected.status_code == 422

    provision_registration_admin(db)
    accepted = client.post("/auth/register", json={
        "username": "ten_char_phrase_signup",
        "password": "correct-password-123",
        "reset_phrase": valid_phrase,
        "reset_phrase_confirmation": valid_phrase,
    })
    assert accepted.status_code == 201

    user = db.query(User).filter_by(username="ten_char_phrase_signup").one()
    app.dependency_overrides.pop(get_current_user, None)
    headers = auth_headers(user)

    rejected_update = client.put("/auth/recovery-phrase", headers=headers, json={
        "current_password": "correct-password-123",
        "reset_phrase": short_phrase,
        "reset_phrase_confirmation": short_phrase,
    })
    assert rejected_update.status_code == 422

    # Re-authenticate because successful recovery-phrase updates invalidate the current token.
    headers = auth_headers(user)
    accepted_update = client.put("/auth/recovery-phrase", headers=headers, json={
        "current_password": "correct-password-123",
        "reset_phrase": valid_phrase,
        "reset_phrase_confirmation": valid_phrase,
    })
    assert accepted_update.status_code == 200

def test_admin_approval_delivers_single_use_reset_token_privately(client, db, auth_headers):
    admin = User(username="recovery_admin", role="ADMIN", is_verified=True,
                 password_hash=hash_password("admin-password-123"))
    customer = User(username="recovery_customer", password_hash=hash_password("old-password-123"),
                    reset_phrase_hash=hash_password(PHRASE), is_verified=True)
    db.add_all([admin, customer]); db.commit(); db.refresh(admin); db.refresh(customer)
    submitted = client.post("/auth/recovery-requests", json={"username":customer.username,"reset_phrase":PHRASE})
    assert submitted.status_code == 202
    body = submitted.json()
    assert body["receipt"] and body["request_id"]
    app.dependency_overrides.pop(get_current_user, None)
    admin_headers = auth_headers(admin)
    pending = client.get("/admin/password-reset-requests", headers=admin_headers)
    assert pending.status_code == 200
    assert pending.json()[0]["username"] == customer.username
    assert "receipt" not in str(pending.json())
    assert "reset_token" not in str(pending.json())
    approved = client.post(f"/admin/password-reset-requests/{body['request_id']}/decision",
        json={"approved":True}, headers=admin_headers)
    assert approved.status_code == 200
    delivered = client.post(f"/auth/recovery-requests/{body['request_id']}/status",
        json={"receipt":body["receipt"]})
    assert delivered.status_code == 200
    token = delivered.json()["reset_token"]
    assert delivered.json()["expires_in_seconds"] == 300
    second_delivery = client.post(f"/auth/recovery-requests/{body['request_id']}/status",
        json={"receipt":body["receipt"]})
    assert second_delivery.json()["reset_token"] != token
    stale_token = token
    token = second_delivery.json()["reset_token"]
    stale = client.post("/auth/password-reset", json={"reset_token":stale_token,
        "new_password":"replacement-password-456", "password_confirmation":"replacement-password-456"})
    assert stale.status_code == 400
    reset_request = db.query(PasswordResetRequest).filter_by(id=body["request_id"]).one()
    reset_request.reset_token_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    expired = client.post("/auth/password-reset", json={"reset_token":token,
        "new_password":"replacement-password-456", "password_confirmation":"replacement-password-456"})
    assert expired.status_code == 400
    refreshed_delivery = client.post(f"/auth/recovery-requests/{body['request_id']}/status",
        json={"receipt":body["receipt"]})
    token = refreshed_delivery.json()["reset_token"]
    old_token = create_access_token(customer)
    changed = client.post("/auth/password-reset", json={"reset_token":token,
        "new_password":"replacement-password-456", "password_confirmation":"replacement-password-456"})
    assert changed.status_code == 200
    replay = client.post("/auth/password-reset", json={"reset_token":token,
        "new_password":"another-password-789", "password_confirmation":"another-password-789"})
    assert replay.status_code == 400
    db.refresh(customer)
    assert customer.failed_login_attempts == 0 and customer.locked_until is None
    assert customer.token_version == 1
    old_session = client.get("/auth/me", headers={"Authorization":f"Bearer {old_token}"})
    assert old_session.status_code == 401
    new_login = client.post("/auth/login", json={"username":customer.username,"password":"replacement-password-456"})
    assert new_login.status_code == 200

def test_recovery_requests_enforce_30_minute_cooldown(client, db):
    user = User(username="recovery_cooldown", reset_phrase_hash=hash_password(PHRASE))
    db.add(user); db.commit()
    first = client.post("/auth/recovery-requests", json={"username":user.username,"reset_phrase":PHRASE})
    assert first.status_code == 202 and "receipt" in first.json()
    second = client.post("/auth/recovery-requests", json={"username":user.username,"reset_phrase":PHRASE})
    assert second.status_code == 429

def test_recovery_requests_enforce_three_per_rolling_24_hours(client, db):
    now = datetime.now(timezone.utc)
    user = User(username="recovery_daily_limit", reset_phrase_hash=hash_password(PHRASE))
    db.add(user); db.commit(); db.refresh(user)
    for index, age in enumerate((timedelta(minutes=31), timedelta(hours=2), timedelta(hours=4))):
        db.add(PasswordResetRequest(user_id=user.id,
            receipt_hash=hashlib.sha256(f"receipt-{index}".encode()).hexdigest(),
            status="REJECTED", created_at=now-age, expires_at=now+timedelta(hours=1)))
    db.commit()
    response = client.post("/auth/recovery-requests", json={"username":user.username,"reset_phrase":PHRASE})
    assert response.status_code == 429

def test_recovery_status_does_not_accept_receipt_in_query_string(client, db):
    user = User(username="receipt_query_rejected", reset_phrase_hash=hash_password(PHRASE))
    db.add(user)
    db.commit()
    submitted = client.post("/auth/recovery-requests", json={
        "username": user.username, "reset_phrase": PHRASE
    }).json()
    response = client.get(
        f"/auth/recovery-requests/{submitted['request_id']}/status",
        params={"receipt": submitted["receipt"]},
    )
    assert response.status_code == 405


def test_invalid_recovery_receipt_cannot_read_request_status(client, db):
    user = User(username="receipt_owner", reset_phrase_hash=hash_password(PHRASE))
    db.add(user); db.commit()
    submitted = client.post("/auth/recovery-requests", json={"username":user.username,"reset_phrase":PHRASE}).json()
    response = client.post(f"/auth/recovery-requests/{submitted['request_id']}/status",
                           json={"receipt":"x"*40})
    assert response.status_code == 404

# Verifies login attempts against unknown usernames are rate-limited by client network as well.
def test_login_ip_rate_limit_covers_unknown_usernames(client):
    for _ in range(10):
        response = client.post("/auth/login", json={"username":"not-a-real-user","password":"wrong-password-123"})
        assert response.status_code in (401, 429)
    blocked = client.post("/auth/login", json={"username":"another-unknown-user","password":"wrong-password-123"})
    assert blocked.status_code == 429

def test_existing_user_can_enroll_recovery_phrase_with_current_password(client, db, auth_headers):
    user = User(username="existing_user_enrollment",
        password_hash=hash_password("existing-password-123"), is_verified=True)
    db.add(user); db.commit(); db.refresh(user)
    app.dependency_overrides.pop(get_current_user, None)
    headers = auth_headers(user)
    response = client.put("/auth/recovery-phrase", headers=headers, json={
        "current_password":"existing-password-123",
        "reset_phrase":PHRASE,
        "reset_phrase_confirmation":PHRASE,
    })
    assert response.status_code == 200
    db.refresh(user)
    assert user.reset_phrase_hash and user.reset_phrase_hash != PHRASE
    assert user.token_version == 1
    assert client.get("/auth/me", headers=headers).status_code == 401

def test_registration_ip_rate_limit(client, db):
    provision_registration_admin(db)
    for index in range(5):
        response = client.post("/auth/register", json={
            "username":f"ip_registered_{index}",
            "password":"registration-password-123",
            "reset_phrase":PHRASE,
            "reset_phrase_confirmation":PHRASE,
        })
        assert response.status_code == 201
    blocked = client.post("/auth/register", json={
        "username":"ip_registered_blocked",
        "password":"registration-password-123",
        "reset_phrase":PHRASE,
        "reset_phrase_confirmation":PHRASE,
    })
    assert blocked.status_code == 429

def test_wrong_recovery_phrase_does_not_create_a_request(client, db):
    user = User(username="wrong_phrase_user", reset_phrase_hash=hash_password(PHRASE))
    db.add(user); db.commit()
    response = client.post("/auth/recovery-requests", json={
        "username":user.username, "reset_phrase":"incorrect phrase supplied here"
    })
    assert response.status_code == 202
    assert "request_id" not in response.json()
    assert db.query(PasswordResetRequest).filter_by(user_id=user.id).count() == 0

def test_unverified_customer_cannot_review_password_recovery_requests(client, db, auth_headers):
    customer = User(username="not_an_admin_reviewer", role="CUSTOMER", is_verified=True)
    db.add(customer); db.commit(); db.refresh(customer)
    app.dependency_overrides.pop(get_current_user, None)
    response = client.get("/admin/password-reset-requests", headers=auth_headers(customer))
    assert response.status_code == 403

def test_five_failed_recovery_phrase_checks_do_not_globally_lock_user(client, db):
    user = User(username="phrase_lockout_user", reset_phrase_hash=hash_password(PHRASE))
    db.add(user); db.commit(); db.refresh(user)
    for _ in range(5):
        response = client.post("/auth/recovery-requests", json={
            "username":user.username, "reset_phrase":"incorrect recovery phrase"
        })
        assert response.status_code == 202
    db.refresh(user)
    assert user.recovery_phrase_locked_until is None
    assert user.recovery_phrase_failures == 0
    # Public response remains generic even while this source tuple is throttled.
    blocked = client.post("/auth/recovery-requests", json={
        "username":user.username, "reset_phrase":PHRASE
    })
    assert blocked.status_code in (202, 429)
    if blocked.status_code == 202:
        assert blocked.json()["detail"] == "If the supplied recovery details are valid, a request can be submitted."


def _open_recovery_request(db, user, suffix, status="PENDING"):
    request = PasswordResetRequest(
        user_id=user.id,
        receipt_hash=hashlib.sha256(suffix.encode()).hexdigest(),
        status=status,
        created_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
        reset_token_hash=hashlib.sha256((suffix + "-token").encode()).hexdigest()
            if status == "APPROVED" else None,
        reset_token_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5)
            if status == "APPROVED" else None,
    )
    db.add(request)
    db.flush()
    return request


def test_approved_recovery_request_expires_and_cannot_mint_another_token(client, db, auth_headers):
    admin = User(username="approval_expiry_admin", role="ADMIN", is_verified=True,
                 password_hash=hash_password("admin-password-123"))
    customer = User(username="approval_expiry_customer",
                    password_hash=hash_password("old-password-123"),
                    reset_phrase_hash=hash_password(PHRASE), is_verified=True)
    db.add_all([admin, customer])
    db.commit()
    db.refresh(admin)
    db.refresh(customer)

    submitted = client.post("/auth/recovery-requests", json={
        "username": customer.username, "reset_phrase": PHRASE
    }).json()
    app.dependency_overrides.pop(get_current_user, None)
    approved = client.post(
        f"/admin/password-reset-requests/{submitted['request_id']}/decision",
        json={"approved": True}, headers=auth_headers(admin),
    )
    assert approved.status_code == 200

    request = db.query(PasswordResetRequest).filter_by(id=submitted["request_id"]).one()
    assert request.expires_at <= request.decided_at + timedelta(minutes=15)

    request.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    status_response = client.post(
        f"/auth/recovery-requests/{request.id}/status",
        json={"receipt": submitted["receipt"]},
    )
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "EXPIRED"
    assert "reset_token" not in status_response.json()


def test_recovery_phrase_change_cancels_all_open_recovery_requests(client, db, auth_headers):
    user = User(username="phrase_change_cancels", is_verified=True,
                password_hash=hash_password("current-password-123"),
                reset_phrase_hash=hash_password(PHRASE))
    db.add(user)
    db.commit()
    db.refresh(user)
    pending = _open_recovery_request(db, user, "phrase-pending")
    approved = _open_recovery_request(db, user, "phrase-approved", status="APPROVED")
    db.commit()
    app.dependency_overrides.pop(get_current_user, None)

    response = client.put("/auth/recovery-phrase", headers=auth_headers(user), json={
        "current_password": "current-password-123",
        "reset_phrase": "a-new-private-recovery-phrase",
        "reset_phrase_confirmation": "a-new-private-recovery-phrase",
    })
    assert response.status_code == 200
    db.refresh(pending)
    db.refresh(approved)
    assert pending.status == "CANCELLED"
    assert approved.status == "CANCELLED"
    assert approved.reset_token_hash is None
    assert approved.reset_token_expires_at is None


def test_password_reset_cancels_other_open_recovery_requests(client, db):
    user = User(username="password_change_cancels",
                password_hash=hash_password("old-password-123"),
                reset_phrase_hash=hash_password(PHRASE))
    db.add(user)
    db.commit()
    db.refresh(user)
    raw_token = "t" * 48
    current = PasswordResetRequest(
        user_id=user.id, receipt_hash=hashlib.sha256(b"current-receipt").hexdigest(),
        status="APPROVED", created_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        reset_token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
        reset_token_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    pending = _open_recovery_request(db, user, "password-pending")
    other_approved = _open_recovery_request(db, user, "password-approved", status="APPROVED")
    db.add(current)
    db.commit()

    response = client.post("/auth/password-reset", json={
        "reset_token": raw_token,
        "new_password": "replacement-password-456",
        "password_confirmation": "replacement-password-456",
    })
    assert response.status_code == 200
    db.refresh(current)
    db.refresh(pending)
    db.refresh(other_approved)
    assert current.consumed_at is not None
    assert pending.status == "CANCELLED"
    assert other_approved.status == "CANCELLED"
    assert other_approved.reset_token_hash is None


def test_operator_credential_scripts_cancel_open_recovery_requests(db):
    from scripts.provision_admin import provision_admin
    from scripts.set_user_password import set_user_password

    provision_target = User(username="script_provision_cancels",
                            password_hash=hash_password("old-password-123"),
                            reset_phrase_hash=hash_password(PHRASE))
    password_target = User(username="script_password_cancels",
                           password_hash=hash_password("old-password-123"),
                           reset_phrase_hash=hash_password(PHRASE))
    db.add_all([provision_target, password_target])
    db.commit()
    db.refresh(provision_target)
    db.refresh(password_target)

    provision_request = _open_recovery_request(db, provision_target, "script-provision")
    password_request = _open_recovery_request(db, password_target, "script-password")
    db.commit()

    provision_admin(db, provision_target.username, "new-admin-password-123", confirm_existing=True)
    set_user_password(db, password_target.username, "new-customer-password-123")
    db.flush()

    db.refresh(provision_request)
    db.refresh(password_request)
    assert provision_request.status == "CANCELLED"
    assert password_request.status == "CANCELLED"


def test_login_failures_are_scoped_to_username_and_source_ip_not_global_user_lock(client, db):
    from fastapi.testclient import TestClient

    user = User(username="ip_scoped_login", password_hash=hash_password("correct-password-123"))
    db.add(user)
    db.commit()
    db.refresh(user)

    first_ip = TestClient(app, client=("203.0.113.10", 41000))
    second_ip = TestClient(app, client=("203.0.113.11", 41000))
    try:
        for _ in range(4):
            response = first_ip.post("/auth/login", json={
                "username": user.username, "password": "incorrect-password-123"
            })
            assert response.status_code in (401, 429)
            assert response.json()["detail"] == "Invalid username or password"
        db.refresh(user)
        assert user.locked_until is None
        assert user.failed_login_attempts == 0

        # A different source IP must not inherit the attacker's throttle state.
        legitimate = second_ip.post("/auth/login", json={
            "username": user.username, "password": "correct-password-123"
        })
        assert legitimate.status_code == 200
    finally:
        first_ip.close()
        second_ip.close()


def test_recovery_phrase_failures_do_not_globally_lock_the_user(client, db):
    user = User(username="ip_scoped_phrase", password_hash=hash_password("correct-password-123"),
                reset_phrase_hash=hash_password(PHRASE))
    db.add(user)
    db.commit()
    for _ in range(5):
        response = client.post("/auth/recovery-requests", json={
            "username": user.username, "reset_phrase": "incorrect recovery phrase"
        })
        assert response.status_code == 202
        assert response.json()["detail"] == (
            "If the supplied recovery details are valid, a request can be submitted."
        )
    db.refresh(user)
    assert user.recovery_phrase_locked_until is None
    assert user.recovery_phrase_failures == 0


def test_recovery_unknown_user_and_wrong_phrase_have_identical_public_response(client, db):
    user = User(username="generic_recovery_response",
                reset_phrase_hash=hash_password(PHRASE))
    db.add(user)
    db.commit()
    unknown = client.post("/auth/recovery-requests", json={
        "username": "no_such_recovery_user", "reset_phrase": "incorrect recovery phrase"
    })
    known_wrong = client.post("/auth/recovery-requests", json={
        "username": user.username, "reset_phrase": "incorrect recovery phrase"
    })
    assert unknown.status_code == known_wrong.status_code == 202
    assert unknown.json() == known_wrong.json()


def test_recovery_phrase_change_bad_password_does_not_set_global_user_lockout(client, db, auth_headers):
    user = User(username="phrase_change_ip_scope", is_verified=True,
                password_hash=hash_password("correct-password-123"))
    db.add(user)
    db.commit()
    db.refresh(user)
    app.dependency_overrides.pop(get_current_user, None)
    headers = auth_headers(user)
    for _ in range(4):
        response = client.put("/auth/recovery-phrase", headers=headers, json={
            "current_password": "incorrect-password-123",
            "reset_phrase": PHRASE,
            "reset_phrase_confirmation": PHRASE,
        })
        assert response.status_code in (401, 429)
    db.refresh(user)
    assert user.locked_until is None
    assert user.failed_login_attempts == 0


def test_login_unknown_username_and_wrong_password_have_identical_response(client, db):
    user = User(username="generic_login_response",
                password_hash=hash_password("correct-password-123"))
    db.add(user)
    db.commit()
    known = client.post("/auth/login", json={
        "username": user.username, "password": "incorrect-password-123"
    })
    unknown = client.post("/auth/login", json={
        "username": "no_such_login_user", "password": "incorrect-password-123"
    })
    assert known.status_code == unknown.status_code == 401
    assert known.json() == unknown.json() == {
        "detail": "Invalid username or password"
    }
