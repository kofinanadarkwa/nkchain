"""Authentication and Asset Registry authorization integration tests."""

from types import SimpleNamespace

from app.core.security import get_current_user
from app.main import app


def test_registration_login_and_bearer_authenticated_account_creation(client, monkeypatch):
    monkeypatch.setenv(
        "JWT_SECRET_KEY",
        "test-only-secret-key-that-is-long-enough-for-hmac",
    )
    registration = client.post(
        "/users/",
        json={"username": "auth_customer", "password": "CorrectHorseBattery12!"},
    )
    assert registration.status_code == 201
    user_id = registration.json()["id"]

    user = client.post(
        "/auth/token",
        json={"username": "auth_customer", "password": "CorrectHorseBattery12!"},
    )
    assert user.status_code == 200
    token = user.json()["access_token"]

    # Exercise the real bearer-token dependency rather than the fixture identity.
    app.dependency_overrides.pop(get_current_user, None)
    response = client.post(
        "/accounts/",
        json={"user_id": user_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 201
    assert response.json()["user_id"] == user_id


def test_unverified_customer_cannot_mutate_asset_registry(client):
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1, role="CUSTOMER", is_verified=False
    )
    response = client.post(
        "/assets/",
        json={"symbol": "TEST", "name": "Test Asset", "decimal_places": 6},
    )
    assert response.status_code == 403


def test_verified_admin_can_register_and_deactivate_asset(client):
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1, role="ADMIN", is_verified=True
    )
    created = client.post(
        "/assets/",
        json={"symbol": "TEST", "name": "Test Asset", "decimal_places": 6},
    )
    assert created.status_code == 201
    assert created.json()["is_active"] is True

    deactivated = client.patch(
        "/assets/TEST/status",
        json={"is_active": False},
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
