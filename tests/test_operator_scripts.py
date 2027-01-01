"""Regression tests for trusted operator credential and admin provisioning scripts."""

import pytest
from datetime import datetime, timezone

from app.core.security import hash_identifier, hash_password
from app.models import User
from app.models.audit import AuditLog
from app.models.auth_attempt import AuthAttempt
from scripts.provision_admin import provision_admin
from scripts.set_user_password import set_user_password


def _seed_throttle_rows(db, username):
    username_hash = hash_identifier(f"auth-throttle-user:{username.strip().casefold()}")
    rows = [
        AuthAttempt(
            action=action,
            key_hash=hash_identifier(f"{action}:{username}:{ip}"),
            username_hash=username_hash,
            failure_count=4,
            locked_until=None,
            updated_at=datetime.now(timezone.utc),
        )
        for action, ip in (
            ("login", "203.0.113.10"),
            ("login", "203.0.113.11"),
            ("recovery", "203.0.113.10"),
            ("recovery-phrase-change", "203.0.113.10"),
        )
    ]
    db.add_all(rows)
    db.flush()
    return username_hash


def test_set_user_password_clears_all_auth_throttles_and_writes_operator_audit(db):
    user = User(
        username="operator_password_target",
        password_hash=hash_password("old-password-123"),
        failed_login_attempts=5,
        locked_until=None,
        recovery_phrase_failures=3,
        recovery_phrase_locked_until=None,
    )
    db.add(user)
    db.flush()
    username_hash = _seed_throttle_rows(db, user.username)
    db.commit()

    set_user_password(db, user.username, "replacement-password-456")
    db.commit()

    db.refresh(user)
    assert db.query(AuthAttempt).filter_by(username_hash=username_hash).count() == 0
    assert user.failed_login_attempts == 0
    assert user.locked_until is None
    assert user.recovery_phrase_failures == 0
    assert user.recovery_phrase_locked_until is None

    audit = db.query(AuditLog).filter_by(
        action="USER_PASSWORD_RESET_BY_OPERATOR",
        target_type="USER",
        target_id=str(user.id),
    ).one()
    assert audit.actor_user_id is None
    assert audit.actor_source == "TRUSTED_LOCAL_OPERATOR"
    assert audit.details["sessions_invalidated"] is True


def test_provision_admin_clears_throttles_and_audits_privilege_change(db):
    user = User(
        username="operator_admin_target",
        password_hash=hash_password("old-password-123"),
        role="CUSTOMER",
        is_verified=False,
        failed_login_attempts=4,
        recovery_phrase_failures=2,
    )
    db.add(user)
    db.flush()
    username_hash = _seed_throttle_rows(db, user.username)
    db.commit()

    provision_admin(db, user.username, "replacement-admin-password-456", confirm_existing=True)
    db.commit()

    db.refresh(user)
    assert user.role == "ADMIN" and user.is_verified is True
    assert user.failed_login_attempts == 0 and user.recovery_phrase_failures == 0
    assert db.query(AuthAttempt).filter_by(username_hash=username_hash).count() == 0

    audit = db.query(AuditLog).filter_by(
        action="ADMIN_ACCOUNT_PROVISIONED",
        target_type="USER",
        target_id=str(user.id),
    ).one()
    assert audit.actor_user_id is None
    assert audit.actor_source == "TRUSTED_LOCAL_OPERATOR"
    assert audit.details["created"] is False
    assert audit.details["previous_role"] == "CUSTOMER"


def test_provision_admin_refuses_existing_account_without_explicit_confirmation(db):
    user = User(
        username="operator_confirmation_required",
        password_hash=hash_password("old-password-123"),
        role="CUSTOMER",
        is_verified=False,
    )
    db.add(user)
    db.commit()
    original_password_hash = user.password_hash

    with pytest.raises(ValueError, match="Explicit confirmation"):
        provision_admin(db, user.username, "replacement-admin-password-456")

    db.refresh(user)
    assert user.role == "CUSTOMER"
    assert user.is_verified is False
    assert user.password_hash == original_password_hash
    assert db.query(AuditLog).filter_by(target_id=str(user.id)).count() == 0


def test_initial_admin_provisioning_is_audited_without_fabricating_actor(db):
    admin = provision_admin(db, "first_operator_admin", "first-admin-password-123")
    db.commit()

    audit = db.query(AuditLog).filter_by(
        action="ADMIN_ACCOUNT_PROVISIONED",
        target_type="USER",
        target_id=str(admin.id),
    ).one()
    assert audit.actor_user_id is None
    assert audit.actor_source == "TRUSTED_LOCAL_OPERATOR"
    assert audit.details["created"] is True
