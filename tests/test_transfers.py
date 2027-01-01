# NKCHAIN FILE SUMMARY
# Purpose: Transfer idempotency, validation and reversal tests.
# Why this file matters: protects against duplicate movement, changed-payload key reuse and invalid compensating postings.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
End-to-end tests for the transfer API.

These tests send HTTP requests through FastAPI's TestClient
to verify that the API, application services and ledger work
together correctly.
"""

from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from types import SimpleNamespace

from app.main import app
from app.database.connection import get_db
from app.core.security import get_current_user
from app.models import User, Account
from app.models.audit import AuditLog
from app.models.ledger.entry import LedgerEntry
from app.models.ledger.transaction import LedgerTransaction
from app.database.initialization import initialize_system_accounts
from app.database.test_connection import TestSessionLocal
from app.services.asset_service import register_asset
from app.services.ledger_service import fund_account, reverse_transaction
from app.services.transfer_service import transfer_funds
from app.services import ledger_service


@pytest.fixture
# Creates a FastAPI test client bound to the isolated test database for transfer API scenarios.
def client(db):
    """
    Overrides the database dependency so API requests use
    the isolated test database session from conftest.py.
    """

    # Overrides the API database dependency with the dedicated test session factory.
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


# Creates two test users and accounts and funds the sender so API transfer scenarios start from known balances.
def prepare_transfer_accounts(db, alice_username, bob_username):
    """
    Creates the users, customer accounts, registered asset
    and required system account for a transfer test.
    """

    # Register USDT independently of the customer accounts.
    register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=6,
    )

    # Create the system account required for external funding.
    initialize_system_accounts(db)

    # Create the customers.
    alice = User(username=alice_username)
    bob = User(username=bob_username)

    db.add_all([alice, bob])
    db.commit()

    # Create customer accounts.
    # Assets are identified by ledger entries, not stored
    # directly on the Account model.
    alice_account = Account(
        user_id=alice.id,
        account_type="USER",
    )

    bob_account = Account(
        user_id=bob.id,
        account_type="USER",
    )

    db.add_all([alice_account, bob_account])
    db.commit()

    return alice_account, bob_account


# Verifies a successful API transfer and confirms a repeated reference cannot create a second posting.
def test_api_transfer_success_and_duplicate_conflict(client, db):
    alice_account, bob_account = prepare_transfer_accounts(
        db=db,
        alice_username="api_alice",
        bob_username="api_bob",
    )

    # Fund Alice through the ledger service.
    fund_account(
        db=db,
        account_id=alice_account.id,
        asset="USDT",
        amount=Decimal("200"),
        reference="api-fund-alice",
    )
    db.commit()

    payload = {
        "sender_account_id": alice_account.id,
        "receiver_account_id": bob_account.id,
        "asset": "USDT",
        "amount": "50.00",
        "reference": "unique-api-ref-001",
    }

    # First request: the transfer should succeed.
    response = client.post("/transfers/", json=payload)

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "COMPLETED"
    assert data["reference"] == "unique-api-ref-001"
    posted_transaction = db.query(LedgerTransaction).filter_by(
        reference="unique-api-ref-001"
    ).one()
    assert posted_transaction.request_hash is not None
    assert len(posted_transaction.request_hash) == 64

    # Reusing the same reference and identical payload returns the original posting.
    duplicate_response = client.post("/transfers/", json=payload)

    assert duplicate_response.status_code == 200
    assert duplicate_response.json()["transaction_id"] == data["transaction_id"]

    changed_payload = {**payload, "amount": "51.00"}
    changed_retry = client.post("/transfers/", json=changed_payload)
    assert changed_retry.status_code == 409
    assert "Idempotency reference" in changed_retry.json()["detail"]
# Verifies the API returns a controlled error when a sender lacks sufficient ledger balance.
def test_api_transfer_insufficient_funds(client, db):
    alice_account, bob_account = prepare_transfer_accounts(
        db=db,
        alice_username="api_alice_poor",
        bob_username="api_bob_poor",
    )

    payload = {
        "sender_account_id": alice_account.id,
        "receiver_account_id": bob_account.id,
        "asset": "USDT",
        "amount": "50.00",
        "reference": "api-insufficient-funds",
    }

    # Alice has no funds, so the API must reject the transfer.
    response = client.post("/transfers/", json=payload)

    assert response.status_code == 400
    assert response.json()["detail"] == "Insufficient funds for transfer"


@pytest.mark.parametrize(
    "sender_type, receiver_type, expected_detail",
    [
        (
            "USER",
            "SYSTEM",
            "Transfers can only be sent to user accounts",
        ),
        (
            "SYSTEM",
            "USER",
            "Sender account not found",
        ),
        (
            "SYSTEM",
            "SYSTEM",
            "Sender account not found",
        ),
    ],
)
# Verifies public transfer requests cannot use internal SYSTEM accounts as customer senders or receivers.
def test_api_transfer_rejects_system_accounts(
    client,
    db,
    sender_type,
    receiver_type,
    expected_detail,
):
    """
    Verifies that ordinary transfers are restricted to USER accounts.

    System accounts must be accessed through dedicated financial
    operations rather than the ordinary transfer endpoint.
    """

    alice_account, bob_account = prepare_transfer_accounts(
        db=db,
        alice_username="restriction_alice",
        bob_username="restriction_bob",
    )

    # Retrieve the existing EXTERNAL_FUNDING system account.
    external_funding = (
        db.query(Account)
        .filter(Account.code == "EXTERNAL_FUNDING")
        .one()
    )

    # Create another system account for the SYSTEM-to-SYSTEM test.
    internal_settlement = Account(
        account_type="SYSTEM",
        code="INTERNAL_SETTLEMENT",
    )

    db.add(internal_settlement)
    db.commit()

    # Select the sender according to the test scenario.
    sender_account = (
        alice_account
        if sender_type == "USER"
        else external_funding
    )

    # Select the receiver according to the test scenario.
    if receiver_type == "USER":
        receiver_account = bob_account
    elif sender_type == "USER":
        receiver_account = external_funding
    else:
        receiver_account = internal_settlement

    payload = {
        "sender_account_id": sender_account.id,
        "receiver_account_id": receiver_account.id,
        "asset": "USDT",
        "amount": "10.00",
        "reference": f"restricted-{sender_type}-{receiver_type}",
    }

    response = client.post("/transfers/", json=payload)

    expected_status = 404 if sender_type == "SYSTEM" else 400
    assert response.status_code == expected_status
    assert response.json()["detail"] == expected_detail



# Verifies transaction participants can inspect the exact decimal debit and credit postings while unrelated users cannot.
def test_transaction_inspection_returns_exact_postings_to_participants(client, db):
    alice_account, bob_account = prepare_transfer_accounts(
        db=db,
        alice_username="inspection_alice",
        bob_username="inspection_bob",
    )

    # The sender must have a ledger-backed balance before the transfer.
    fund_account(
        db=db,
        account_id=alice_account.id,
        asset="USDT",
        amount=Decimal("20"),
        reference="inspection-fund-alice",
    )
    db.commit()

    payload = {
        "sender_account_id": alice_account.id,
        "receiver_account_id": bob_account.id,
        "asset": "USDT",
        "amount": "12.345678",
        "reference": "inspection-transfer-001",
    }
    created = client.post("/transfers/", json=payload)
    assert created.status_code == 200

    # The sender can inspect the transaction and see the exact debit/credit rows.
    sender_view = client.get("/transfers/inspection-transfer-001")
    assert sender_view.status_code == 200
    sender_data = sender_view.json()
    assert sender_data["reference"] == payload["reference"]
    assert len(sender_data["entries"]) == 2

    sender_posting, receiver_posting = sender_data["entries"]
    assert sender_posting["account_id"] == alice_account.id
    assert sender_posting["account_type"] == "USER"
    assert sender_posting["asset"] == "USDT"
    assert Decimal(sender_posting["debit"]) == Decimal("0")
    assert Decimal(sender_posting["credit"]) == Decimal("12.345678")

    assert receiver_posting["account_id"] == bob_account.id
    assert receiver_posting["account_type"] == "USER"
    assert receiver_posting["asset"] == "USDT"
    assert Decimal(receiver_posting["debit"]) == Decimal("12.345678")
    assert Decimal(receiver_posting["credit"]) == Decimal("0")

    # The receiver is also a participant and can inspect the same postings.
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=bob_account.user_id, role="CUSTOMER", is_verified=True
    )
    receiver_view = client.get("/transfers/inspection-transfer-001")
    assert receiver_view.status_code == 200
    assert receiver_view.json()["entries"] == sender_data["entries"]

    # An unrelated identity must not learn that the reference or postings exist.
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=99999, role="CUSTOMER", is_verified=True
    )
    unrelated_view = client.get("/transfers/inspection-transfer-001")
    assert unrelated_view.status_code == 404
    assert unrelated_view.json()["detail"] == "Transaction not found"



# Creates a completed transaction fixture used by reversal authorization, idempotency and concurrency tests.
def _create_reversal_test_transaction(client, db, reference):
    """Create and fund a customer transfer that can be reversed."""
    sender, receiver = prepare_transfer_accounts(
        db=db,
        alice_username=f"{reference}_sender",
        bob_username=f"{reference}_receiver",
    )
    fund_account(
        db=db,
        account_id=sender.id,
        asset="USDT",
        amount=Decimal("100"),
        reference=f"{reference}-funding",
    )
    db.commit()
    response = client.post(
        "/transfers/",
        json={
            "sender_account_id": sender.id,
            "receiver_account_id": receiver.id,
            "asset": "USDT",
            "amount": "25",
            "reference": reference,
        },
    )
    assert response.status_code == 200
    return response.json()["transaction_id"]


# Verifies simultaneous reversal requests using the same reference resolve to one compensating transaction.
def test_concurrent_reversal_requests_with_same_reference_are_idempotent(client, db):
    """Two simultaneous retries must return one persisted reversal."""
    original_id = _create_reversal_test_transaction(
        client, db, "concurrent-reversal-same-reference"
    )
    barrier = Barrier(2)
    reversal_reference = "concurrent-reversal-idempotency-key"

    # Submits one reversal request in the concurrency test and captures its result.
    def reverse_once():
        with TestSessionLocal() as session:
            barrier.wait(timeout=10)
            reversal = reverse_transaction(
                db=session,
                transaction_id=original_id,
                reference=reversal_reference,
            )
            session.commit()
            return reversal.id

    with ThreadPoolExecutor(max_workers=2) as executor:
        reversal_ids = list(executor.map(lambda _: reverse_once(), range(2)))

    assert reversal_ids[0] == reversal_ids[1]
    assert (
        db.query(LedgerTransaction)
        .filter(LedgerTransaction.reversal_of_id == original_id)
        .count()
        == 1
    )


# Verifies concurrent requests with different references cannot create multiple reversals of one original transaction.
def test_concurrent_reversal_requests_with_different_references_only_reverse_once(
    client, db
):
    """Competing distinct reversal keys cannot create two compensating events."""
    original_id = _create_reversal_test_transaction(
        client, db, "concurrent-reversal-different-references"
    )
    barrier = Barrier(2)

    def reverse_once(reference):
        with TestSessionLocal() as session:
            barrier.wait(timeout=10)
            try:
                reversal = reverse_transaction(
                    db=session,
                    transaction_id=original_id,
                    reference=reference,
                )
                session.commit()
                return ("success", reversal.id)
            except ValueError as exc:
                session.rollback()
                assert "already been reversed" in str(exc)
                return ("conflict", None)

    references = ["concurrent-reversal-key-a", "concurrent-reversal-key-b"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(reverse_once, references))

    assert sum(outcome[0] == "success" for outcome in outcomes) == 1
    assert sum(outcome[0] == "conflict" for outcome in outcomes) == 1
    assert (
        db.query(LedgerTransaction)
        .filter(LedgerTransaction.reversal_of_id == original_id)
        .count()
        == 1
    )


# Forces reversal balance validation to fail and verifies no partial reversal header or postings remain.
def test_reversal_validation_failure_rolls_back_header_and_postings(
    client, db, monkeypatch
):
    """A failure after reversal rows are flushed must leave no partial reversal."""
    original_id = _create_reversal_test_transaction(
        client, db, "reversal-rollback-original"
    )
    original_entry_count = (
        db.query(LedgerEntry)
        .filter(LedgerEntry.transaction_id == original_id)
        .count()
    )

    # Injects a deterministic balance-validation failure to test reversal rollback behavior.
    def fail_balance_validation(_db, _transaction_id):
        raise ValueError("Injected reversal balance-validation failure")

    monkeypatch.setattr(
        ledger_service, "_assert_transaction_balanced", fail_balance_validation
    )
    response = client.post(
        f"/transfers/{original_id}/reverse",
        json={"reference": "reversal-rollback-attempt"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Injected reversal balance-validation failure"

    db.expire_all()
    assert (
        db.query(LedgerTransaction)
        .filter(LedgerTransaction.reversal_of_id == original_id)
        .count()
        == 0
    )
    assert (
        db.query(LedgerEntry)
        .filter(LedgerEntry.transaction_id == original_id)
        .count()
        == original_entry_count
    )



# Verifies simultaneous retries with the same idempotency key return the same financial transaction.
def test_concurrent_transfer_retries_with_same_reference_return_same_transaction(
    client, db
):
    """Concurrent identical requests return one transaction, not a conflict."""
    sender, receiver = prepare_transfer_accounts(
        db=db,
        alice_username="concurrent_transfer_sender",
        bob_username="concurrent_transfer_receiver",
    )
    fund_account(
        db=db,
        account_id=sender.id,
        asset="USDT",
        amount=Decimal("100"),
        reference="concurrent-transfer-funding",
    )
    db.commit()

    barrier = Barrier(2)
    reference = "concurrent-transfer-idempotency-key"

    # Submits one transfer attempt in the concurrency test and returns the resulting transaction identity.
    def submit_once():
        with TestSessionLocal() as session:
            barrier.wait(timeout=10)
            transaction = transfer_funds(
                db=session,
                sender_account_id=sender.id,
                receiver_account_id=receiver.id,
                asset="USDT",
                amount=Decimal("25.00"),
                reference=reference,
            )
            session.commit()
            return transaction.id

    with ThreadPoolExecutor(max_workers=2) as executor:
        transaction_ids = list(executor.map(lambda _: submit_once(), range(2)))

    assert transaction_ids[0] == transaction_ids[1]
    assert (
        db.query(LedgerTransaction)
        .filter(LedgerTransaction.reference == reference)
        .count()
        == 1
    )
    assert ledger_service.get_account_balance(db, sender.id, "USDT") == Decimal("75")
    assert ledger_service.get_account_balance(db, receiver.id, "USDT") == Decimal("25")


# Verifies reusing an idempotency reference with a changed amount is rejected rather than treated as a valid retry.
def test_concurrent_transfer_reuse_with_different_payload_is_rejected(client, db):
    """A shared key cannot authorize two different transfer payloads."""
    sender, receiver = prepare_transfer_accounts(
        db=db,
        alice_username="concurrent_transfer_conflict_sender",
        bob_username="concurrent_transfer_conflict_receiver",
    )
    fund_account(
        db=db,
        account_id=sender.id,
        asset="USDT",
        amount=Decimal("100"),
        reference="concurrent-transfer-conflict-funding",
    )
    db.commit()

    barrier = Barrier(2)
    reference = "concurrent-transfer-conflict-key"
    amounts = [Decimal("20"), Decimal("30")]

    def submit_once(amount):
        with TestSessionLocal() as session:
            barrier.wait(timeout=10)
            try:
                transaction = transfer_funds(
                    db=session,
                    sender_account_id=sender.id,
                    receiver_account_id=receiver.id,
                    asset="USDT",
                    amount=amount,
                    reference=reference,
                )
                session.commit()
                return ("success", transaction.id)
            except ValueError as exc:
                session.rollback()
                assert "Idempotency reference" in str(exc)
                return ("conflict", None)

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(submit_once, amounts))

    assert sum(outcome[0] == "success" for outcome in outcomes) == 1
    assert sum(outcome[0] == "conflict" for outcome in outcomes) == 1
    assert (
        db.query(LedgerTransaction)
        .filter(LedgerTransaction.reference == reference)
        .count()
        == 1
    )
    assert ledger_service.get_account_balance(db, sender.id, "USDT") in {
        Decimal("80"), Decimal("70")
    }
    assert ledger_service.get_account_balance(db, receiver.id, "USDT") in {
        Decimal("20"), Decimal("30")
    }



# Verifies an administrator reversal produces one attributable audit event linking the original and compensating transaction.
def test_admin_reversal_is_audited_once_with_actor_and_both_transaction_ids(client, db):
    """A reversal audit record identifies its actor and survives idempotent retries."""
    original_id = _create_reversal_test_transaction(
        client, db, "audited-reversal-original"
    )
    admin = User(
        username="reversal_audit_admin",
        role="ADMIN",
        is_verified=True,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)

    # The client fixture's default identity is useful for creating the
    # customer transfer; switch to the persisted administrator for reversal.
    app.dependency_overrides[get_current_user] = lambda: admin
    payload = {"reference": "audited-reversal-reference"}
    first = client.post(f"/transfers/{original_id}/reverse", json=payload)
    assert first.status_code == 200
    reversal_id = first.json()["transaction_id"]
    assert first.json()["reversal_of_id"] == original_id

    retry = client.post(f"/transfers/{original_id}/reverse", json=payload)
    assert retry.status_code == 200
    assert retry.json()["transaction_id"] == reversal_id

    logs = (
        db.query(AuditLog)
        .filter(
            AuditLog.action == "TRANSACTION_REVERSED",
            AuditLog.target_type == "TRANSACTION",
            AuditLog.target_id == str(original_id),
        )
        .all()
    )
    assert len(logs) == 1
    assert logs[0].actor_user_id == admin.id
    assert logs[0].details == {
        "original_transaction_id": original_id,
        "reversal_transaction_id": reversal_id,
        "reference": "audited-reversal-reference",
    }

# Verifies a locked recipient can still receive a normal customer transfer; lockout is strictly an authentication control.
def test_locked_recipient_can_receive_transfer(client, db):
    sender_account, receiver_account = prepare_transfer_accounts(
        db=db, alice_username="locked_recipient_sender", bob_username="locked_recipient_target"
    )
    receiver = db.query(User).filter(User.id == receiver_account.user_id).one()
    receiver.locked_until = datetime.now(timezone.utc) + timedelta(minutes=30)
    fund_account(db=db, account_id=sender_account.id, asset="USDT",
                 amount=Decimal("25"), reference="locked-recipient-funding")
    db.commit()
    response = client.post("/transfers/", json={
        "sender_account_id": sender_account.id, "receiver_account_id": receiver_account.id,
        "asset": "USDT", "amount": "10.00", "reference": "transfer-to-locked-recipient"
    })
    assert response.status_code == 200


def test_transfer_reference_with_slash_is_retrievable_for_legacy_compatibility(client, db):
    """Historical references containing slashes remain retrievable by participants."""
    sender, receiver = prepare_transfer_accounts(
        db=db,
        alice_username="slash_reference_sender",
        bob_username="slash_reference_receiver",
    )
    fund_account(
        db=db,
        account_id=sender.id,
        asset="USDT",
        amount=Decimal("20"),
        reference="slash-reference-funding",
    )
    db.commit()

    # Simulate a row written by an older version before URL-safe references
    # were enforced. New API requests must not create this reference shape.
    from app.models.asset import Asset
    asset = db.query(Asset).filter_by(symbol="USDT").one()
    legacy = LedgerTransaction(
        reference="legacy/transfer/001",
        status="COMPLETED",
    )
    db.add(legacy)
    db.flush()
    db.add_all([
        LedgerEntry(
            transaction_id=legacy.id,
            account_id=sender.id,
            asset_id=asset.id,
            debit=Decimal("0"),
            credit=Decimal("5.00"),
        ),
        LedgerEntry(
            transaction_id=legacy.id,
            account_id=receiver.id,
            asset_id=asset.id,
            debit=Decimal("5.00"),
            credit=Decimal("0"),
        ),
    ])
    db.commit()

    # A slash-bearing reference must still be resolved as one reference,
    # rather than interpreted as multiple URL path segments.
    from urllib.parse import quote
    retrieved = client.get(f"/transfers/{quote('legacy/transfer/001', safe='')}")
    assert retrieved.status_code == 200
    assert retrieved.json()["reference"] == "legacy/transfer/001"


def test_new_transfer_references_reject_path_separators(client, db):
    """New references use URL-safe characters so their identity is unambiguous."""
    sender, receiver = prepare_transfer_accounts(
        db=db,
        alice_username="invalid_reference_sender",
        bob_username="invalid_reference_receiver",
    )
    response = client.post("/transfers/", json={
        "sender_account_id": sender.id,
        "receiver_account_id": receiver.id,
        "asset": "USDT",
        "amount": "1.00",
        "reference": "new/reference/001",
    })
    assert response.status_code == 422
