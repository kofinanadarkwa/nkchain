# NKCHAIN FILE SUMMARY
# Purpose: User lifecycle and management regression tests.
# Why this file matters: protects identity creation and administrative state changes from regressions.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
End-to-end tests for the user API.

These tests send HTTP requests through FastAPI's TestClient
to verify that user creation and retrieval work correctly
across the API, service and database layers.
"""

import pytest
from fastapi.testclient import TestClient
from types import SimpleNamespace

from app.main import app
from app.database.connection import get_db
from app.core.security import get_current_user
from app.models import User


@pytest.fixture
# Creates a FastAPI test client whose database dependency and authenticated principal are overridden for isolated user API tests.
def client(db):
    """
    Overrides the database dependency so API requests use
    the isolated test database session from conftest.py.
    """

    # Yields the test database session to API requests so test mutations remain inside the fixture-managed database.
    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1, role="ADMIN", is_verified=True
    )

    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


# Verifies a user can be created through the HTTP endpoint and that the resulting identity is persisted with safe response fields.
def test_api_create_user(client, db):
    """
    Verifies that a user can be created successfully
    and persisted in the database.
    """

    payload = {
        "username": "new_test_user",
        "password": "CorrectHorseBattery12!",
        "reset_phrase": "a-private-recovery-phrase-with-words",
        "reset_phrase_confirmation": "a-private-recovery-phrase-with-words",
    }

    from scripts.provision_admin import provision_admin
    provision_admin(db, "bootstrap_admin_for_user_test", "bootstrap-password-123")
    db.commit()

    response = client.post("/users/", json=payload)

    assert response.status_code == 201

    data = response.json()

    assert data["id"] is not None
    assert data["username"] == "new_test_user"
    assert data["created_at"] is not None

    # Verify that the user was persisted in the database.
    user = (
        db.query(User)
        .filter(User.id == data["id"])
        .first()
    )

    assert user is not None
    assert user.username == "new_test_user"


# Verifies username uniqueness is enforced and duplicate registration returns HTTP 409.
def test_api_create_user_rejects_duplicate_username(client, db):
    """
    Verifies that duplicate usernames are rejected
    with HTTP 409 Conflict.
    """

    payload = {
        "username": "duplicate_user",
        "password": "CorrectHorseBattery12!",
        "reset_phrase": "a-private-recovery-phrase-with-words",
        "reset_phrase_confirmation": "a-private-recovery-phrase-with-words",
    }

    from scripts.provision_admin import provision_admin
    provision_admin(db, "bootstrap_admin_for_duplicate_test", "bootstrap-password-123")
    db.commit()

    first_response = client.post("/users/", json=payload)

    assert first_response.status_code == 201

    second_response = client.post("/users/", json=payload)

    assert second_response.status_code == 409
    assert second_response.json()["detail"] == (
        "A user with this username already exists"
    )


# Verifies Pydantic rejects a request that omits the required username.
def test_api_create_user_rejects_missing_username(client):
    """
    Verifies that requests without a username fail
    Pydantic request validation.
    """

    response = client.post("/users/", json={})

    assert response.status_code == 422


# Verifies the schema's maximum username length is enforced before persistence.
def test_api_create_user_rejects_username_longer_than_50_characters(client):
    """
    Verifies that usernames exceeding the 50-character limit
    are rejected by Pydantic request validation.
    """

    payload = {
        "username": "a" * 51,
        "password": "CorrectHorseBattery12!",
        "reset_phrase": "a-private-recovery-phrase-with-words",
        "reset_phrase_confirmation": "a-private-recovery-phrase-with-words",
    }

    response = client.post("/users/", json=payload)

    assert response.status_code == 422


# Verifies the administrator user-list endpoint returns registered users in stable ID order.
def test_api_list_users(client, db):
    """
    Verifies that all registered users are returned
    in ascending ID order.
    """

    first_user = User(username="first_test_user")
    second_user = User(username="second_test_user")

    db.add_all([first_user, second_user])
    db.commit()
    db.refresh(first_user)
    db.refresh(second_user)

    response = client.get("/users/")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 2

    returned_user_ids = [
        user["id"] for user in data
    ]

    assert returned_user_ids == [
        first_user.id,
        second_user.id,
    ]


# Verifies an empty user table returns a successful empty collection.
def test_api_list_users_returns_empty_list(client):
    """
    Verifies that an empty users table returns
    an empty list rather than an error.
    """

    response = client.get("/users/")

    assert response.status_code == 200
    assert response.json() == []
