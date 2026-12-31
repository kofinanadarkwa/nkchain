# NKCHAIN FILE SUMMARY
# Purpose: Authentication and administrator workflow integration tests.
# Why this file matters: verifies authentication, session invalidation and privileged API operations.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Regression tests for authentication, sessions and administrator capabilities."""
from app.core.security import get_current_user, hash_password
from app.main import app
from app.models import User


# Creates a user with a chosen role and verification state for authentication and administrator integration scenarios.
def make_user(db, username, role="CUSTOMER", verified=True):
    user = User(username=username, role=role, is_verified=verified)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


# Verifies login returns a token, profile and permissions derived from the user's current state.
def test_login_returns_profile_and_permissions(client, db):
    user = User(
        username="auth_workflow_customer",
        password_hash=hash_password("long-password-123"),
        is_verified=True,
    )
    db.add(user)
    db.commit()
    response = client.post(
        "/auth/login",
        json={"username": "auth_workflow_customer", "password": "long-password-123"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["is_verified"] is True
    assert "account:read" in body["permissions"]
    assert "funding:create" not in body["permissions"]
    assert body["access_token"]


# Verifies unverified users receive only profile access and cannot be granted financial capabilities by the client.
def test_unverified_user_gets_profile_only_permissions(client, db, auth_headers):
    user = make_user(db, "pending_auth_workflow", verified=False)
    app.dependency_overrides.pop(get_current_user, None)
    headers = auth_headers(user)
    response = client.get("/auth/permissions", headers=headers)
    assert response.status_code == 200
    assert response.json()["permissions"] == ["profile:read"]
    assert client.get("/accounts/", headers=headers).status_code == 403


# Verifies logout persists token revocation so the same bearer token is rejected afterward.
def test_logout_revokes_current_token(client, db, auth_headers):
    user = make_user(db, "logout_auth_workflow")
    app.dependency_overrides.pop(get_current_user, None)
    headers = auth_headers(user)
    assert client.get("/auth/me", headers=headers).status_code == 200
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/auth/me", headers=headers).status_code == 401


# Verifies a verified administrator can change another user's verification state and that the action is recorded in the audit log.
def test_verified_admin_can_verify_user_and_audit_action(client, db, auth_headers):
    admin = make_user(db, "verified_auth_admin", role="ADMIN")
    customer = make_user(db, "awaiting_auth", verified=False)
    app.dependency_overrides.pop(get_current_user, None)
    headers = auth_headers(admin)
    response = client.patch(
        f"/users/{customer.id}/verification",
        json={"is_verified": True},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["is_verified"] is True
    logs = client.get("/admin/audit-logs", headers=headers)
    assert logs.status_code == 200
    assert logs.json()[0]["action"] == "USER_VERIFICATION_CHANGED"
    admin_permissions = client.get("/auth/permissions", headers=headers).json()["permissions"]
    assert "funding:create" in admin_permissions


# Verifies an administrator password reset increments token_version and invalidates previously issued sessions.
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

    login = client.post(
        "/auth/login",
        json={"username": customer.username, "password": "new-password-456"},
    )
    assert login.status_code == 200
    assert client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    ).status_code == 200


# Verifies trusted local administrator provisioning invalidates all earlier sessions for the affected user.
def test_operator_admin_provisioning_invalidates_old_sessions(client, db):
    """Elevating a customer must not silently elevate an already-issued JWT."""
    from app.core.security import create_access_token
    from scripts.provision_admin import provision_admin

    user = make_user(db, "operator_promoted_customer", verified=False)
    old_token = create_access_token(user)
    old_headers = {"Authorization": f"Bearer {old_token}"}
    app.dependency_overrides.pop(get_current_user, None)
    assert client.get("/auth/me", headers=old_headers).status_code == 200

    provision_admin(db, user.username, "new-admin-password-123")
    db.commit()

    assert client.get("/auth/me", headers=old_headers).status_code == 401
    db.refresh(user)
    assert user.role == "ADMIN"
    assert user.is_verified is True
    new_headers = {"Authorization": f"Bearer {create_access_token(user)}"}
    current = client.get("/auth/me", headers=new_headers)
    assert current.status_code == 200
    assert current.json()["role"] == "ADMIN"


# Verifies trusted local password recovery invalidates existing sessions without relying on an API login flow.
def test_operator_password_reset_invalidates_old_sessions(client, db):
    """The local password-reset utility must revoke sessions as well as API resets."""
    from app.core.security import create_access_token
    from scripts.set_user_password import set_user_password

    user = make_user(db, "operator_password_reset")
    old_token = create_access_token(user)
    old_headers = {"Authorization": f"Bearer {old_token}"}
    app.dependency_overrides.pop(get_current_user, None)
    assert client.get("/auth/me", headers=old_headers).status_code == 200

    set_user_password(db, user.username, "replacement-password-123")
    db.commit()

    assert client.get("/auth/me", headers=old_headers).status_code == 401
    db.refresh(user)
    new_headers = {"Authorization": f"Bearer {create_access_token(user)}"}
    assert client.get("/auth/me", headers=new_headers).status_code == 200
