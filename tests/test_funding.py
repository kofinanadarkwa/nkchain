# NKCHAIN FILE SUMMARY
# Purpose: Verify the administrator-only system funding workflow end to end.
# Why this file matters: protects account targeting, authorization, balanced postings, audit attribution and retry safety.
# These tests use the isolated PostgreSQL test database, never the application database.

"""API tests for administrator-only system funding."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.database.connection import get_db
from app.core.security import get_current_user
from app.database.initialization import initialize_system_accounts
from app.database.test_connection import TestSessionLocal
from app.models import Account, User
from app.models.audit import AuditLog
from app.models.ledger.entry import LedgerEntry
from app.models.ledger.transaction import LedgerTransaction
from app.services.asset_service import register_asset
from app.services.ledger_service import get_account_balance
from app.services.funding_service import fund_user_account


@pytest.fixture
def funding_context(db):
    """Create an administrator, customer, active asset and system funding account."""
    initialize_system_accounts(db)
    register_asset(db, "DEMOUSD", "Demo USD", 2)
    admin = User(username="funding_admin", role="ADMIN", is_verified=True)
    customer = User(username="funding_customer", role="CUSTOMER", is_verified=True)
    db.add_all([admin, customer])
    db.commit()
    db.refresh(admin)
    db.refresh(customer)
    account = Account(user_id=customer.id, account_type="USER")
    db.add(account)
    db.commit()
    db.refresh(account)
    return admin, customer, account


@pytest.fixture
def funding_client(db, funding_context):
    """Bind requests to the isolated test DB and a replaceable authenticated identity."""
    identity = {"user": funding_context[0]}
    previous_overrides = app.dependency_overrides.copy()

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: identity["user"]
    client = TestClient(app)
    client.identity = identity
    try:
        yield client
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)


def _payload(account_id, amount="100.00", reference="admin-funding-001"):
    return {
        "account_id": account_id,
        "asset": "DEMOUSD",
        "amount": amount,
        "reference": reference,
    }


def test_verified_admin_can_list_customer_accounts_for_funding(
    funding_client, funding_context
):
    _admin, customer, account = funding_context
    response = funding_client.get("/admin/accounts")
    assert response.status_code == 200
    assert response.json() == [{
        "account_id": account.id,
        "user_id": customer.id,
        "username": customer.username,
        "account_type": "USER",
    }]


def test_verified_admin_can_fund_customer_account_atomically_and_audit_it(
    funding_client, funding_context, db
):
    admin, _customer, account = funding_context
    response = funding_client.post("/admin/funding", json=_payload(account.id))

    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "COMPLETED"
    assert result["reference"] == "admin-funding-001"
    assert get_account_balance(db, account.id, "DEMOUSD") == Decimal("100.00")

    transaction = db.query(LedgerTransaction).filter_by(reference="admin-funding-001").one()
    entries = db.query(LedgerEntry).filter_by(transaction_id=transaction.id).all()
    assert len(entries) == 2
    assert sum((entry.debit for entry in entries), Decimal("0")) == Decimal("100.00")
    assert sum((entry.credit for entry in entries), Decimal("0")) == Decimal("100.00")
    customer_entry = next(entry for entry in entries if entry.account_id == account.id)
    assert customer_entry.debit == Decimal("100.00")
    assert customer_entry.credit == Decimal("0")

    audit = db.query(AuditLog).filter_by(
        action="ACCOUNT_FUNDED", target_type="ACCOUNT", target_id=str(account.id)
    ).one()
    assert audit.actor_user_id == admin.id
    assert audit.details["transaction_id"] == transaction.id
    assert audit.details["reference"] == "admin-funding-001"


def test_funding_retry_is_idempotent_and_changed_payload_conflicts(
    funding_client, funding_context, db
):
    _admin, _customer, account = funding_context
    first = funding_client.post("/admin/funding", json=_payload(account.id))
    retry = funding_client.post("/admin/funding", json=_payload(account.id))

    assert first.status_code == retry.status_code == 200
    assert first.json()["transaction_id"] == retry.json()["transaction_id"]
    posted_transaction = db.query(LedgerTransaction).filter_by(
        reference="admin-funding-001"
    ).one()
    assert posted_transaction.request_hash is not None
    assert len(posted_transaction.request_hash) == 64
    assert get_account_balance(db, account.id, "DEMOUSD") == Decimal("100.00")
    assert db.query(AuditLog).filter_by(action="ACCOUNT_FUNDED").count() == 1

    changed = funding_client.post(
        "/admin/funding",
        json=_payload(account.id, amount="101.00"),
    )
    assert changed.status_code == 409
    assert "Funding reference" in changed.json()["detail"]
    assert get_account_balance(db, account.id, "DEMOUSD") == Decimal("100.00")


def test_verified_customer_cannot_use_system_funding_endpoint(
    funding_client, funding_context
):
    _admin, customer, account = funding_context
    funding_client.identity["user"] = customer

    assert funding_client.get("/admin/accounts").status_code == 403
    response = funding_client.post("/admin/funding", json=_payload(account.id))

    assert response.status_code == 403
    assert response.json()["detail"] == "A verified administrator is required"


def test_funding_rejects_non_customer_accounts(funding_client, db):
    system_account = db.query(Account).filter_by(code="EXTERNAL_FUNDING").one()
    response = funding_client.post("/admin/funding", json=_payload(system_account.id))
    assert response.status_code == 404
    assert response.json()["detail"] == "Customer account not found"


def test_funding_rejects_inactive_asset(funding_client, funding_context, db):
    from app.models.asset import Asset

    _admin, _customer, account = funding_context
    asset = db.query(Asset).filter_by(symbol="DEMOUSD").one()
    asset.is_active = False
    db.commit()

    response = funding_client.post("/admin/funding", json=_payload(account.id))
    assert response.status_code == 400
    assert get_account_balance(db, account.id, "DEMOUSD") == Decimal("0")



def test_concurrent_identical_funding_requests_create_one_transaction(
    funding_context, db
):
    """Independent sessions racing on one reference resolve to one posting."""
    _admin, _customer, account = funding_context
    barrier = Barrier(2)

    def fund_once():
        with TestSessionLocal() as session:
            barrier.wait(timeout=10)
            transaction = fund_user_account(
                db=session,
                account_id=account.id,
                asset="DEMOUSD",
                amount=Decimal("100.00"),
                reference="concurrent-admin-funding",
            )
            session.commit()
            return transaction.id

    with ThreadPoolExecutor(max_workers=2) as executor:
        transaction_ids = list(executor.map(lambda _: fund_once(), range(2)))

    assert transaction_ids[0] == transaction_ids[1]
    assert (
        db.query(LedgerTransaction)
        .filter_by(reference="concurrent-admin-funding")
        .count()
        == 1
    )
    assert get_account_balance(db, account.id, "DEMOUSD") == Decimal("100.00")



def test_unverified_admin_cannot_access_funding_workflow(
    funding_client, funding_context
):
    admin, _customer, account = funding_context
    funding_client.identity["user"] = SimpleNamespace(
        id=admin.id, role="ADMIN", is_verified=False
    )

    accounts_response = funding_client.get("/admin/accounts")
    funding_response = funding_client.post(
        "/admin/funding", json=_payload(account.id)
    )

    assert accounts_response.status_code == 403
    assert funding_response.status_code == 403
    assert accounts_response.json()["detail"] == (
        "Your NKChain account is awaiting verification"
    )
