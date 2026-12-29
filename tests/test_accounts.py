# NKCHAIN FILE SUMMARY
# Purpose: Account endpoint and ownership regression tests.
# Why this file matters: protects the customer account boundary against ownership leaks and invalid account behavior.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
End-to-end tests for the account API.

These tests send HTTP requests through FastAPI's TestClient
to verify that account creation and retrieval work correctly
across the API, service and database layers.

Database constraint tests verify that invalid account configurations
are rejected by the database itself.
"""

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import User, Account


# Creates a user fixture for account endpoint tests so each scenario can focus on account behavior.
def create_test_user(db, username):
    """
    Creates and persists a test customer.

    Returns the database-generated User instance.
    """

    user = User(username=username)

    db.add(user)
    db.commit()
    db.refresh(user)

    return user


# Verifies an authenticated user can create an account and that the API returns the expected account representation.
def test_api_create_account(client, db):
    """
    Verifies that an account can be created for an existing user.
    """

    user = create_test_user(db, "account_create_user")

    payload = {
        "user_id": user.id,
    }

    response = client.post("/accounts/", json=payload)

    assert response.status_code == 201

    data = response.json()

    assert data["user_id"] == user.id
    assert data["account_type"] == "USER"
    assert data["code"] is None

    # Verify that the account was persisted in the database.
    account = (
        db.query(Account)
        .filter(Account.id == data["id"])
        .first()
    )

    assert account is not None
    assert account.user_id == user.id


# Verifies account creation cannot attach an account to a nonexistent or caller-selected user.
def test_api_create_account_rejects_unknown_user(client):
    """
    Verifies that an account cannot be created for a nonexistent user.
    """

    response = client.post(
        "/accounts/",
        json={"user_id": 999999},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "You can only create accounts for yourself"


# Verifies an owner can retrieve their account by ID.
def test_api_get_account(client, db):
    """
    Verifies that an existing account can be retrieved by ID.
    """

    user = create_test_user(db, "account_retrieval_user")

    account = Account(
        user_id=user.id,
        account_type="USER",
    )

    db.add(account)
    db.commit()
    db.refresh(account)

    response = client.get(f"/accounts/{account.id}")

    assert response.status_code == 200

    data = response.json()

    assert data["id"] == account.id
    assert data["user_id"] == user.id
    assert data["account_type"] == "USER"


# Verifies a missing account is reported as not found rather than exposing unrelated data.
def test_api_get_account_rejects_unknown_account(client):
    """
    Verifies that retrieving a nonexistent account returns HTTP 404.
    """

    response = client.get("/accounts/999999")

    assert response.status_code == 404
    assert response.json()["detail"] == "Account not found"


# Verifies the account-list endpoint returns accounts belonging to the requested authenticated user.
def test_api_get_user_accounts(client, db):
    """
    Verifies that all accounts belonging to a customer are returned.
    """

    user = create_test_user(db, "multiple_accounts_user")

    first_account = Account(
        user_id=user.id,
        account_type="USER",
    )

    second_account = Account(
        user_id=user.id,
        account_type="USER",
    )

    db.add_all([first_account, second_account])
    db.commit()

    response = client.get(f"/accounts/user/{user.id}")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 2

    returned_account_ids = {account["id"] for account in data}

    assert returned_account_ids == {
        first_account.id,
        second_account.id,
    }


# Verifies a valid user with no accounts receives an empty collection rather than an error.
def test_api_get_user_accounts_returns_empty_list(client, db):
    """
    Verifies that an existing customer without accounts
    receives an empty list rather than an error.
    """

    user = create_test_user(db, "no_accounts_user")

    response = client.get(f"/accounts/user/{user.id}")

    assert response.status_code == 200
    assert response.json() == []


# Verifies account listing does not disclose or accept a nonexistent user identity.
def test_api_get_user_accounts_rejects_unknown_user(client):
    """
    Verifies that requesting accounts for a nonexistent user
    returns HTTP 404.
    """

    response = client.get("/accounts/user/999999")

    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


# Checks the database constraint rejects account types outside USER and SYSTEM, protecting the account model's finite type set.
def test_account_rejects_invalid_account_type(db):
    """
    Verifies that the database rejects unsupported account types.
    """

    account = Account(
        user_id=None,
        account_type="INVALID",
        code="INVALID_ACCOUNT",
    )

    db.add(account)

    with pytest.raises(IntegrityError):
        db.flush()

    db.rollback()


# Checks a USER account cannot be persisted without a customer owner.
def test_user_account_requires_user_id(db):
    """
    Verifies that USER accounts must belong to a customer.
    """

    account = Account(
        user_id=None,
        account_type="USER",
        code=None,
    )

    db.add(account)

    with pytest.raises(IntegrityError):
        db.flush()

    db.rollback()


# Checks a SYSTEM account must carry its stable system code and cannot masquerade as a customer account.
def test_system_account_requires_code(db):
    """
    Verifies that SYSTEM accounts must have a system code.
    """

    account = Account(
        user_id=None,
        account_type="SYSTEM",
        code=None,
    )

    db.add(account)

    with pytest.raises(IntegrityError):
        db.flush()

    db.rollback()


# Checks system account codes remain unique so one operational purpose cannot resolve to ambiguous accounts.
def test_system_account_rejects_duplicate_code(db):
    """
    Verifies that system-account codes must be unique.
    """

    first_account = Account(
        user_id=None,
        account_type="SYSTEM",
        code="EXTERNAL_FUNDING",
    )

    db.add(first_account)
    db.flush()

    second_account = Account(
        user_id=None,
        account_type="SYSTEM",
        code="EXTERNAL_FUNDING",
    )

    db.add(second_account)

    with pytest.raises(IntegrityError):
        db.flush()

    db.rollback()
