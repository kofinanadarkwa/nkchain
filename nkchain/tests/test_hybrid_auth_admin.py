"""Regression tests for hybrid-client authentication and admin capabilities."""
from app.models import User
from app.models.audit import AuditLog


def make_user(db, username, role="CUSTOMER", verified=True):
    user = User(username=username, role=role, is_verified=verified)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_login_alias_returns_cli_profile_and_permissions(client, db):
    from app.core.security import hash_password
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
    response = client.get("/auth/permissions", headers=auth_headers(user))
    assert response.status_code == 200
    assert response.json()["permissions"] == ["profile:read"]
    assert client.get("/accounts/", headers=auth_headers(user)).status_code == 403


def test_logout_revokes_current_token(client, db, auth_headers):
    user = make_user(db, "logout_hybrid")
    headers = auth_headers(user)
    assert client.get("/auth/me", headers=headers).status_code == 200
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_verified_admin_can_verify_user_and_audit_action(client, db, auth_headers):
    admin = make_user(db, "verified_hybrid_admin", role="ADMIN")
    customer = make_user(db, "awaiting_hybrid", verified=False)
    response = client.patch(
        f"/users/{customer.id}/verification",
        json={"is_verified": True},
        headers=auth_headers(admin),
    )
    assert response.status_code == 200
    assert response.json()["is_verified"] is True
    logs = client.get("/admin/audit-logs", headers=auth_headers(admin))
    assert logs.status_code == 200
    assert logs.json()[0]["action"] == "USER_VERIFICATION_CHANGED"
