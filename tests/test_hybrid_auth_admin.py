"""Regression tests for hybrid-client authentication and admin capabilities."""
from app.core.security import get_current_user, hash_password
from app.main import app
from app.models import User


def make_user(db, username, role="CUSTOMER", verified=True):
    user = User(username=username, role=role, is_verified=verified)
    db.add(user); db.commit(); db.refresh(user)
    return user


def test_login_alias_returns_cli_profile_and_permissions(client, db):
    user = User(username="hybrid_customer", password_hash=hash_password("long-password-123"), is_verified=True)
    db.add(user); db.commit()
    response = client.post("/auth/login", json={"username":"hybrid_customer","password":"long-password-123"})
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["is_verified"] is True
    assert "account:read" in body["permissions"]
    assert body["access_token"]


def test_unverified_user_gets_profile_only_permissions(client, db, auth_headers):
    user = make_user(db, "pending_hybrid", verified=False)
    app.dependency_overrides.pop(get_current_user, None)
    headers = auth_headers(user)
    response = client.get("/auth/permissions", headers=headers)
    assert response.status_code == 200
    assert response.json()["permissions"] == ["profile:read"]
    assert client.get("/accounts/", headers=headers).status_code == 403


def test_logout_revokes_current_token(client, db, auth_headers):
    user = make_user(db, "logout_hybrid")
    app.dependency_overrides.pop(get_current_user, None)
    headers = auth_headers(user)
    assert client.get("/auth/me", headers=headers).status_code == 200
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_verified_admin_can_verify_user_and_audit_action(client, db, auth_headers):
    admin = make_user(db, "verified_hybrid_admin", role="ADMIN")
    customer = make_user(db, "awaiting_hybrid", verified=False)
    app.dependency_overrides.pop(get_current_user, None)
    headers = auth_headers(admin)
    response = client.patch(f"/users/{customer.id}/verification",
        json={"is_verified": True}, headers=headers)
    assert response.status_code == 200
    assert response.json()["is_verified"] is True
    logs = client.get("/admin/audit-logs", headers=headers)
    assert logs.status_code == 200
    assert logs.json()[0]["action"] == "USER_VERIFICATION_CHANGED"


def test_admin_password_provisioning_revokes_existing_sessions(client, db, auth_headers):
    admin = make_user(db, "password_reset_admin", role="ADMIN")
    customer = make_user(db, "password_reset_customer")
    customer.password_hash = hash_password("old-password-123")
    db.commit()
    app.dependency_overrides.pop(get_current_user, None)
    admin_headers = auth_headers(admin)
    old_customer_headers = auth_headers(customer)

    before = client.get("/auth/me", headers=old_customer_headers)
    assert before.status_code == 200

    reset = client.patch(
        f"/users/{customer.id}/password",
        json={"password": "new-password-456"},
        headers=admin_headers,
    )
    assert reset.status_code == 200

    after = client.get("/auth/me", headers=old_customer_headers)
    assert after.status_code == 401

    login = client.post("/auth/login", json={
        "username": customer.username,
        "password": "new-password-456",
    })
    assert login.status_code == 200
    assert client.get("/auth/me", headers={
        "Authorization": f"Bearer {login.json()['access_token']}"
    }).status_code == 200
