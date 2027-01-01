# NKCHAIN FILE SUMMARY
# Purpose: Authentication and asset-access integration tests.
# Why this file matters: verifies the interaction between identity state, permissions and asset endpoints rather than only testing isolated helpers.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Authentication and Asset Registry authorization integration tests."""
from app.core.security import get_current_user
from app.main import app
from app.models.user import User


# Exercises registration, login and bearer-authenticated account creation as one end-to-end identity workflow.
def test_registration_login_and_bearer_authenticated_account_creation(client, db, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "test-only-secret-key-that-is-long-enough-for-hmac")
    from scripts.provision_admin import provision_admin
    provision_admin(db, "auth_assets_bootstrap_admin", "bootstrap-password-123")
    db.commit()
    registration = client.post("/users/", json={
        "username": "auth_customer", "password": "CorrectHorseBattery12!", "reset_phrase": "a-private-recovery-phrase-with-words", "reset_phrase_confirmation": "a-private-recovery-phrase-with-words"
    })
    assert registration.status_code == 201
    user_id = registration.json()["id"]
    # Registration deliberately creates an unverified identity. This test
    # promotes it in the fixture DB to exercise the verified account workflow.
    db.query(User).filter(User.id == user_id).update({"is_verified": True})
    db.commit()
    login = client.post("/auth/token", json={
        "username": "auth_customer", "password": "CorrectHorseBattery12!"
    })
    assert login.status_code == 200
    app.dependency_overrides.pop(get_current_user, None)
    response = client.post("/accounts/", json={"user_id": user_id},
        headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert response.status_code == 201
    assert response.json()["user_id"] == user_id


# Verifies an unverified customer cannot perform privileged asset-registry mutations.
def test_unverified_customer_cannot_mutate_asset_registry(client, db, auth_headers):
    from app.core.security import get_current_user
    from app.main import app
    user = User(username="unverified_asset_customer", role="CUSTOMER", is_verified=False)
    db.add(user); db.commit(); db.refresh(user)
    app.dependency_overrides.pop(get_current_user, None)
    response = client.post("/assets/", json={
        "symbol": "TEST", "name": "Test Asset", "decimal_places": 6
    }, headers=auth_headers(user))
    assert response.status_code == 403


# Verifies a verified administrator can register an asset, deactivate it and use the protected registry lifecycle.
def test_verified_admin_can_register_and_deactivate_asset(client, db, auth_headers):
    admin = User(username="asset_test_admin", role="ADMIN", is_verified=True)
    db.add(admin); db.commit(); db.refresh(admin)
    app.dependency_overrides.pop(get_current_user, None)
    headers = auth_headers(admin)
    created = client.post("/assets/", json={
        "symbol": "TEST", "name": "Test Asset", "decimal_places": 6
    }, headers=headers)
    assert created.status_code == 201
    assert created.json()["is_active"] is True
    deactivated = client.patch("/assets/TEST/status", json={"is_active": False}, headers=headers)
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
