# NKCHAIN FILE SUMMARY
# Purpose: Ledger accounting and balance regression tests.
# Why this file matters: protects debit/credit semantics, balance derivation, precision and other financial invariants at the core domain boundary.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
Tests for NKChain's double-entry ledger.

These tests use a dedicated PostgreSQL test database so automated
testing cannot modify the real NKChain database.

The ledger's accounting invariants are more fundamental than the API:
every successful transfer must create balanced debit and credit entries,
and account balances must be derived from those ledger entries.

Each test uses a registered asset and USER accounts. Funding operations
also require the EXTERNAL_FUNDING system account.
"""

from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import User, Account, LedgerEntry, LedgerTransaction
from app.services.asset_service import register_asset
from app.services.ledger_service import (
    create_transfer,
    get_account_balance,
    fund_account,
    _assert_transaction_balanced,
    reverse_transaction,
)
from app.database.initialization import initialize_system_accounts
from app.database.test_connection import TestSessionLocal


# Registers a dedicated test asset so ledger scenarios exercise the same asset-registry rules as production.
def create_test_asset(db):
    """
    Register USDT for the test.

    Ledger entries reference assets by asset_id, so the asset must
    exist before a funding operation or transfer can be recorded.
    """

    asset = register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=6,
    )

    db.commit()

    return asset


# Creates test users and their customer accounts for multi-party ledger scenarios.
def create_user_accounts(db, *usernames):
    """
    Create users and their corresponding USER accounts.

    A user and an account are separate entities: the user represents
    the customer, while the account holds that customer's ledger activity.
    """

    users = [
        User(username=username)
        for username in usernames
    ]

    db.add_all(users)
    db.commit()

    accounts = [
        Account(
            user_id=user.id,
            account_type="USER",
        )
        for user in users
    ]

    db.add_all(accounts)
    db.commit()

    return accounts


# Prepares a funded account using the system funding workflow so subsequent transfer tests have deterministic balances.
def prepare_funding(db):
    """
    Ensure the EXTERNAL_FUNDING system account exists.

    Funding is represented as a balanced ledger transaction between
    the external funding account and the customer's account.
    """

    initialize_system_accounts(db)


# Verifies a transfer produces equal debit and credit postings for the asset.
def test_create_balanced_transfer(db):
    create_test_asset(db)

    sender, receiver = create_user_accounts(
        db,
        "alice",
        "bob",
    )

    prepare_funding(db)

    # Fund the sender before testing a transfer.
    fund_account(
        db=db,
        account_id=sender.id,
        asset="USDT",
        amount=Decimal("200"),
        reference="initial-funding",
    )
    db.commit()

    transaction = create_transfer(
        db=db,
        reference="test-transfer-001",
        sender_account_id=sender.id,
        receiver_account_id=receiver.id,
        asset="USDT",
        amount=Decimal("100"),
    )

    db.commit()

    entries = (
        db.query(LedgerEntry)
        .filter(LedgerEntry.transaction_id == transaction.id)
        .all()
    )

    assert len(entries) == 2

    total_debits = sum(entry.debit for entry in entries)
    total_credits = sum(entry.credit for entry in entries)

    assert total_debits == Decimal("100")
    assert total_credits == Decimal("100")
    assert total_debits == total_credits


# Verifies the ledger rejects a zero-value transfer because it is not a valid monetary movement.
def test_transfer_rejects_zero_amount(db):
    create_test_asset(db)

    sender, receiver = create_user_accounts(
        db,
        "alice",
        "bob",
    )

    with pytest.raises(ValueError):
        create_transfer(
            db=db,
            reference="test-zero-transfer",
            sender_account_id=sender.id,
            receiver_account_id=receiver.id,
            asset="USDT",
            amount=Decimal("0"),
        )


# Verifies negative transfer quantities cannot create inverted or misleading postings.
def test_transfer_rejects_negative_amount(db):
    create_test_asset(db)

    sender, receiver = create_user_accounts(
        db,
        "alice",
        "bob",
    )

    with pytest.raises(ValueError):
        create_transfer(
            db=db,
            reference="test-negative-transfer",
            sender_account_id=sender.id,
            receiver_account_id=receiver.id,
            asset="USDT",
            amount=Decimal("-50"),
        )


# Verifies a failed financial operation leaves no partial transaction or ledger entries after rollback.
def test_failed_transaction_is_rolled_back(db):
    create_test_asset(db)

    sender, receiver = create_user_accounts(
        db,
        "alice_rollback",
        "bob_rollback",
    )

    prepare_funding(db)

    fund_account(
        db=db,
        account_id=sender.id,
        asset="USDT",
        amount=Decimal("100"),
        reference="rollback-test-funding",
    )
    db.commit()

    try:
        create_transfer(
            db=db,
            reference="test-rollback",
            sender_account_id=sender.id,
            receiver_account_id=receiver.id,
            asset="USDT",
            amount=Decimal("100"),
        )

        # Simulate a failure after the transaction and ledger entries
        # have been flushed but before the caller commits the operation.
        raise RuntimeError("Simulated database failure")

    except RuntimeError:
        db.rollback()

    transaction = (
        db.query(LedgerTransaction)
        .filter(
            LedgerTransaction.reference == "test-rollback"
        )
        .first()
    )

    assert transaction is None


# Verifies account balances are derived from aggregate debit and credit postings rather than a mutable stored balance.
def test_account_balance_from_ledger(db):
    create_test_asset(db)

    (account,) = create_user_accounts(
        db,
        "balance_test_user",
    )

    balance = get_account_balance(
        db=db,
        account_id=account.id,
        asset="USDT",
    )

    assert balance == Decimal("0")


# Verifies external funding creates balanced customer and system-account postings.
def test_fund_account(db):
    create_test_asset(db)

    (account,) = create_user_accounts(
        db,
        "funding_test_user",
    )

    prepare_funding(db)

    fund_account(
        db=db,
        account_id=account.id,
        asset="USDT",
        amount=Decimal("1000"),
        reference="funding-test-001",
    )

    db.commit()

    balance = get_account_balance(
        db=db,
        account_id=account.id,
        asset="USDT",
    )

    assert balance == Decimal("1000")


# Verifies a transfer cannot reduce a sender's ledger-derived balance below zero.
def test_transfer_rejects_insufficient_funds(db):
    create_test_asset(db)

    alice, bob = create_user_accounts(
        db,
        "alice_unfunded",
        "bob_unfunded",
    )

    with pytest.raises(
        ValueError,
        match="Insufficient funds for transfer",
    ):
        create_transfer(
            db=db,
            reference="test-insufficient-1",
            sender_account_id=alice.id,
            receiver_account_id=bob.id,
            asset="USDT",
            amount=Decimal("50"),
        )


# Verifies valid transfers succeed while a subsequent spend exceeding the remaining balance is rejected.
def test_transfer_succeeds_with_sufficient_funds_and_rejects_overdraw(db):
    create_test_asset(db)

    alice, bob = create_user_accounts(
        db,
        "alice_funded",
        "bob_funded",
    )

    prepare_funding(db)

    # Give Alice enough funds to complete the first transfer.
    fund_account(
        db=db,
        account_id=alice.id,
        asset="USDT",
        amount=Decimal("100"),
        reference="funding-alice-001",
    )
    db.commit()

    create_transfer(
        db=db,
        reference="transfer-alice-bob-001",
        sender_account_id=alice.id,
        receiver_account_id=bob.id,
        asset="USDT",
        amount=Decimal("40"),
    )

    db.commit()

    assert get_account_balance(
        db,
        alice.id,
        "USDT",
    ) == Decimal("60")

    assert get_account_balance(
        db,
        bob.id,
        "USDT",
    ) == Decimal("40")

    # Alice has only 60 USDT remaining, so this 70 USDT transfer
    # must be rejected to prevent her account from being overdrawn.
    with pytest.raises(
        ValueError,
        match="Insufficient funds for transfer",
    ):
        create_transfer(
            db=db,
            reference="transfer-alice-bob-002",
            sender_account_id=alice.id,
            receiver_account_id=bob.id,
            asset="USDT",
            amount=Decimal("70"),
        )


# Verifies successful ledger posting records the transaction as completed.
def test_transaction_status_is_set_to_completed(db):
    create_test_asset(db)

    (account,) = create_user_accounts(
        db,
        "status_test_user",
    )

    prepare_funding(db)

    transaction = fund_account(
        db=db,
        account_id=account.id,
        asset="USDT",
        amount=Decimal("500"),
        reference="status-test-ref",
    )

    db.commit()

    assert transaction.status == "COMPLETED"


# Verifies transaction references are unique and cannot create duplicate financial events.
def test_duplicate_reference_raises_integrity_error(db):
    create_test_asset(db)

    (account,) = create_user_accounts(
        db,
        "idempotency_user",
    )

    prepare_funding(db)

    # The first operation succeeds and reserves the unique reference.
    fund_account(
        db=db,
        account_id=account.id,
        asset="USDT",
        amount=Decimal("100"),
        reference="unique-ref-100",
    )
    db.commit()

    # Reusing the same reference must fail at the database uniqueness
    # constraint, preventing the same operation from being recorded twice.
    with pytest.raises(IntegrityError):
        fund_account(
            db=db,
            account_id=account.id,
            asset="USDT",
            amount=Decimal("100"),
            reference="unique-ref-100",
        )

    db.rollback()


# Verifies each asset balances independently, preventing unlike assets from offsetting an accounting imbalance.
def test_transaction_cannot_balance_by_netting_different_assets(db):
    """
    A transaction must balance each asset independently; USD-equivalent
    or numeric netting across unrelated assets is not double-entry balance.
    """
    asset_a = register_asset(db, "ASSET_A", "Asset A", 2)
    asset_b = register_asset(db, "ASSET_B", "Asset B", 2)
    user = User(username="cross_asset_balance_user")
    db.add(user)
    db.flush()
    account = Account(user_id=user.id, account_type="USER")
    transaction = LedgerTransaction(
        reference="cross-asset-unbalanced",
        status="COMPLETED",
    )
    db.add_all([account, transaction])
    db.flush()

    # The overall totals match, but neither asset balances independently.
    db.add_all([
        LedgerEntry(
            transaction_id=transaction.id,
            account_id=account.id,
            asset_id=asset_a.id,
            debit=Decimal("10"),
            credit=Decimal("0"),
        ),
        LedgerEntry(
            transaction_id=transaction.id,
            account_id=account.id,
            asset_id=asset_b.id,
            debit=Decimal("0"),
            credit=Decimal("10"),
        ),
    ])
    db.flush()

    with pytest.raises(ValueError, match="not balanced for every asset"):
        _assert_transaction_balanced(db, transaction.id)

    db.rollback()




# Verifies reversal writes equal-and-opposite entries in a new transaction while preserving original ledger evidence.
def test_reversal_posts_compensating_entries_without_mutating_original(db):
    create_test_asset(db)
    sender, receiver = create_user_accounts(db, "reversal_sender", "reversal_receiver")
    prepare_funding(db)
    fund_account(db, sender.id, "USDT", Decimal("100"), "reversal-funding")
    db.commit()

    original = create_transfer(
        db, "original-to-reverse", sender.id, receiver.id, "USDT", Decimal("30")
    )
    db.commit()
    original_entries_before = (
        db.query(LedgerEntry)
        .filter(LedgerEntry.transaction_id == original.id)
        .order_by(LedgerEntry.id)
        .all()
    )
    original_values_before = [
        (entry.account_id, entry.asset_id, entry.debit, entry.credit)
        for entry in original_entries_before
    ]

    reversal = reverse_transaction(db, original.id, "reversal-reference-001")
    db.commit()

    assert reversal.reversal_of_id == original.id
    assert get_account_balance(db, sender.id, "USDT") == Decimal("100")
    assert get_account_balance(db, receiver.id, "USDT") == Decimal("0")

    original_entries_after = (
        db.query(LedgerEntry)
        .filter(LedgerEntry.transaction_id == original.id)
        .order_by(LedgerEntry.id)
        .all()
    )
    assert [
        (entry.account_id, entry.asset_id, entry.debit, entry.credit)
        for entry in original_entries_after
    ] == original_values_before

    # A retry with the same original transaction and reference is idempotent.
    retry = reverse_transaction(db, original.id, "reversal-reference-001")
    assert retry.id == reversal.id


# Verifies reversal cannot remove funds that are no longer available in the affected customer account.
def test_reversal_rejects_when_recipient_has_spent_the_funds(db):
    create_test_asset(db)
    sender, receiver, third_party = create_user_accounts(
        db, "reversal_sender_spent", "reversal_receiver_spent", "reversal_third_party"
    )
    prepare_funding(db)
    fund_account(db, sender.id, "USDT", Decimal("100"), "reversal-spend-funding")
    db.commit()

    original = create_transfer(
        db, "original-spend-reversal", sender.id, receiver.id, "USDT", Decimal("30")
    )
    db.commit()
    create_transfer(
        db, "receiver-spends-funds", receiver.id, third_party.id, "USDT", Decimal("25")
    )
    db.commit()

    with pytest.raises(ValueError, match="Insufficient USDT balance"):
        reverse_transaction(db, original.id, "cannot-reverse-spent-funds")




# Runs overlapping transfers against one sender and verifies row locking prevents concurrent overspending.
def test_concurrent_transfers_cannot_overspend_same_account(db):
    create_test_asset(db)
    sender, receiver_one, receiver_two = create_user_accounts(
        db, "concurrent_sender", "concurrent_receiver_one", "concurrent_receiver_two"
    )
    prepare_funding(db)
    fund_account(db, sender.id, "USDT", Decimal("100"), "concurrent-funding")
    db.commit()

    barrier = Barrier(2)

    # Executes one competing transfer in the concurrency test and reports whether it succeeded or was rejected.
    def attempt(receiver_id: int, reference: str) -> str:
        session = TestSessionLocal()
        try:
            barrier.wait(timeout=10)
            create_transfer(
                db=session,
                reference=reference,
                sender_account_id=sender.id,
                receiver_account_id=receiver_id,
                asset="USDT",
                amount=Decimal("80"),
            )
            session.commit()
            return "completed"
        except ValueError as exc:
            session.rollback()
            if "Insufficient funds" in str(exc):
                return "insufficient"
            raise
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(
            lambda args: attempt(*args),
            [
                (receiver_one.id, "concurrent-transfer-one"),
                (receiver_two.id, "concurrent-transfer-two"),
            ],
        ))

    assert outcomes.count("completed") == 1
    assert outcomes.count("insufficient") == 1
    assert get_account_balance(db, sender.id, "USDT") == Decimal("20")


