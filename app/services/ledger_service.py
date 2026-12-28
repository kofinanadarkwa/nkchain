# NKCHAIN FILE SUMMARY
# Purpose: Core double-entry posting, balance, funding and reversal logic.
# Why this file matters: financial invariants, deterministic row locks and flush-only persistence belong in one service boundary; callers retain atomic commit control.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
This module manages NKChain's core ledger operations.

It is responsible for creating balanced financial transactions,
validating account balances and calculating balances from ledger entries.

The ledger is the ultimate source of truth for account balances.
Balances are derived from debit and credit entries rather than
maintained as independently updated account values.

Financial operations do not commit or roll back the database session.
The caller owns the transaction boundary so that transaction records
and their corresponding ledger entries are committed or rolled back
together as one atomic database operation.
"""

from decimal import Decimal
import hashlib

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.asset import Asset
from app.models.ledger.entry import LedgerEntry
from app.models.ledger.transaction import (
    LedgerTransaction,
    TransactionStatus,
)

from app.services.asset_service import (
    get_active_asset,
    get_asset_by_symbol,
    validate_asset_amount,
)

def _assert_transaction_balanced(db: Session, transaction_id: int) -> None:
    """
    Enforce double-entry equality independently for every asset.

    Netting unlike assets can hide an accounting imbalance, so each
    asset represented in a transaction must balance on its own.
    """
    balances = (
        db.query(
            LedgerEntry.asset_id,
            func.coalesce(func.sum(LedgerEntry.debit), Decimal("0")),
            func.coalesce(func.sum(LedgerEntry.credit), Decimal("0")),
        )
        .filter(LedgerEntry.transaction_id == transaction_id)
        .group_by(LedgerEntry.asset_id)
        .all()
    )
    if not balances or any(debits != credits for _, debits, credits in balances):
        raise ValueError("Ledger transaction is not balanced for every asset")

def create_transfer(
    db: Session,
    reference: str,
    sender_account_id: int,
    receiver_account_id: int,
    asset: str,
    amount: Decimal,
) -> LedgerTransaction:
    """
    Creates a balanced transfer between two accounts.

    The sender is credited, reducing their balance, while the receiver
    is debited, increasing their balance.

    Account records are locked in a consistent order to prevent
    concurrent transfers from overspending the same account.

    The caller owns the database transaction boundary.
    """

    # The reference is the durable audit and retry key, so it must be valid before any posting begins.
    if not reference or not reference.strip():
        raise ValueError("Transaction reference cannot be empty")

    reference = reference.strip()

    # Self-transfers create offsetting rows without an economic movement and complicate reconciliation.
    if sender_account_id == receiver_account_id:
        raise ValueError("Sender and receiver accounts must be different")

    # New postings must use active registry entries; inactive assets remain available only for history.
    registered_asset = get_active_asset(db, asset)

    # Validate before persistence so database numeric coercion cannot silently change a financial amount.
    validate_asset_amount(registered_asset, amount)

    # Ordered row locks serialize spend checks and reduce deadlock risk when transfers overlap.
    locked_accounts = (
        db.query(Account)
        .filter(
            Account.id.in_([sender_account_id, receiver_account_id])
        )
        .order_by(Account.id)
        .with_for_update()
        .all()
    )

    accounts_by_id = {
        account.id: account for account in locked_accounts
    }

    sender_account = accounts_by_id.get(sender_account_id)
    receiver_account = accounts_by_id.get(receiver_account_id)

    if sender_account is None:
        raise ValueError("Sender account not found")

    if receiver_account is None:
        raise ValueError("Receiver account not found")

    # Customer transfers must not bypass controlled system-account workflows such as funding and settlement.
    if sender_account.account_type != "USER":
        raise ValueError("Transfers can only originate from user accounts")

    if receiver_account.account_type != "USER":
        raise ValueError("Transfers can only be sent to user accounts")

    # Read the ledger only after acquiring account locks so a concurrent committed transfer is reflected.
    sender_balance = get_account_balance(
        db=db,
        account_id=sender_account_id,
        asset=registered_asset.symbol,
    )

    if sender_balance < amount:
        raise ValueError("Insufficient funds for transfer")

    # The transaction and its entries share the caller's DB transaction, preventing partial postings.
    transaction = LedgerTransaction(
        reference=reference,
        status=TransactionStatus.COMPLETED.value,
    )

    db.add(transaction)

    # Flush allocates the parent ID while preserving caller-owned atomic commit/rollback.
    db.flush()

    # Under NKChain's debit-minus-credit balance convention, a credit reduces the sender's available funds.
    sender_entry = LedgerEntry(
        transaction_id=transaction.id,
        account_id=sender_account_id,
        asset_id=registered_asset.id,
        debit=Decimal("0"),
        credit=amount,
    )

    # A debit increases the receiver's balance under the ledger's debit-minus-credit convention.
    receiver_entry = LedgerEntry(
        transaction_id=transaction.id,
        account_id=receiver_account_id,
        asset_id=registered_asset.id,
        debit=amount,
        credit=Decimal("0"),
    )

    db.add_all([sender_entry, receiver_entry])

    # Check row-level constraints before returning control to the caller's commit boundary.
    db.flush()

    _assert_transaction_balanced(db, transaction.id)

    return transaction

def reverse_transaction(
    db: Session,
    transaction_id: int,
    reference: str,
) -> LedgerTransaction:
    """
    Post a compensating transaction without changing historical entries.

    The original transaction row is locked before checking for an existing
    reversal. PostgreSQL therefore serializes competing requests for the
    same original transaction. A database unique constraint on
    reversal_of_id is the final safeguard against duplicate reversals.

    Customer accounts that would be credited by the reversal must still
    hold the amount being removed. This prevents a reversal from silently
    creating a negative customer balance.
    """
    if not reference or not reference.strip():
        raise ValueError("Reversal reference cannot be empty")
    reference = reference.strip()
    if len(reference) > 100:
        raise ValueError("Reversal reference cannot exceed 100 characters")

    original = (
        db.query(LedgerTransaction)
        .filter(LedgerTransaction.id == transaction_id)
        .with_for_update()
        .first()
    )
    if original is None:
        raise ValueError("Transaction not found")

    existing_reversal = (
        db.query(LedgerTransaction)
        .filter(LedgerTransaction.reversal_of_id == original.id)
        .first()
    )
    if existing_reversal is not None:
        if existing_reversal.reference == reference:
            return existing_reversal
        raise ValueError("Transaction has already been reversed")

    if original.status != TransactionStatus.COMPLETED.value:
        raise ValueError("Only completed transactions can be reversed")

    original_entries = (
        db.query(LedgerEntry)
        .filter(LedgerEntry.transaction_id == original.id)
        .order_by(LedgerEntry.account_id, LedgerEntry.id)
        .all()
    )
    if not original_entries:
        raise ValueError("Transaction has no ledger entries to reverse")

    account_ids = sorted({entry.account_id for entry in original_entries})
    locked_accounts = (
        db.query(Account)
        .filter(Account.id.in_(account_ids))
        .order_by(Account.id)
        .with_for_update()
        .all()
    )
    accounts = {account.id: account for account in locked_accounts}
    if len(accounts) != len(account_ids):
        raise ValueError("An account referenced by the transaction no longer exists")

    # Reversal credits reduce balances. Aggregate by account and asset so
    # multiple original debit rows cannot each pass against the same balance.
    amounts_to_remove: dict[tuple[int, int], Decimal] = {}
    for entry in original_entries:
        if entry.debit > 0:
            key = (entry.account_id, entry.asset_id)
            amounts_to_remove[key] = amounts_to_remove.get(key, Decimal("0")) + entry.debit

    for (account_id, asset_id), amount in amounts_to_remove.items():
        account = accounts[account_id]
        if account.account_type == "USER":
            asset = db.get(Asset, asset_id)
            balance = get_account_balance(db, account_id, asset.symbol)
            if balance < amount:
                raise ValueError(
                    f"Insufficient {asset.symbol} balance in account {account_id} to reverse transaction"
                )

    reversal = LedgerTransaction(
        reference=reference,
        status=TransactionStatus.COMPLETED.value,
        reversal_of_id=original.id,
        request_hash=hashlib.sha256(
            f"reverse:{original.id}:{reference}".encode("utf-8")
        ).hexdigest(),
    )
    db.add(reversal)
    db.flush()

    # Swap each original debit and credit to create an equal-and-opposite
    # accounting event; the original transaction remains immutable.
    reversing_entries = [
        LedgerEntry(
            transaction_id=reversal.id,
            account_id=entry.account_id,
            asset_id=entry.asset_id,
            debit=entry.credit,
            credit=entry.debit,
        )
        for entry in original_entries
    ]
    db.add_all(reversing_entries)
    db.flush()
    _assert_transaction_balanced(db, reversal.id)
    return reversal

def get_account_balance(
    db: Session,
    account_id: int,
    asset: str,
) -> Decimal:
    """
    Calculates an account's balance for a registered asset.

    The balance is derived from the account's ledger entries:

        Balance = Total Debits - Total Credits

    Inactive assets are still allowed here because historical balances
    must remain accessible even after an asset is deactivated.
    """

    # Historical balances must remain queryable after an asset is disabled for new postings.
    registered_asset = get_asset_by_symbol(db, asset)

    total_debits = (
        db.query(func.coalesce(func.sum(LedgerEntry.debit), 0))
        .filter(
            LedgerEntry.account_id == account_id,
            LedgerEntry.asset_id == registered_asset.id,
        )
        .scalar()
    )

    total_credits = (
        db.query(func.coalesce(func.sum(LedgerEntry.credit), 0))
        .filter(
            LedgerEntry.account_id == account_id,
            LedgerEntry.asset_id == registered_asset.id,
        )
        .scalar()
    )

    # Derive the balance from immutable postings rather than maintaining a second mutable balance.
    return Decimal(str(total_debits)) - Decimal(str(total_credits))

def fund_account(
    db: Session,
    account_id: int,
    asset: str,
    amount: Decimal,
    reference: str,
) -> LedgerTransaction:
    """
    Funds a user account through the EXTERNAL_FUNDING system account.

    The customer account is debited, increasing its balance, while
    the system funding account is credited.

    The caller owns the database transaction boundary.
    """

    # Funding references must remain unique audit keys so the same external event cannot be posted twice.
    if not reference or not reference.strip():
        raise ValueError("Transaction reference cannot be empty")

    reference = reference.strip()

    # Funding must obey the same active-asset and precision rules as customer transfers.
    registered_asset = get_active_asset(db, asset)

    validate_asset_amount(registered_asset, amount)

    # Lock both sides in ID order so funding cannot race with transfers or other funding operations.
    locked_accounts = (
        db.query(Account)
        .filter(
            or_(
                Account.id == account_id,
                Account.code == "EXTERNAL_FUNDING",
            )
        )
        .order_by(Account.id)
        .with_for_update()
        .all()
    )

    customer_account = next(
        (
            account for account in locked_accounts
            if account.id == account_id
        ),
        None,
    )

    system_account = next(
        (
            account for account in locked_accounts
            if account.code == "EXTERNAL_FUNDING"
        ),
        None,
    )

    if customer_account is None:
        raise ValueError("Customer account not found")

    if customer_account.account_type != "USER":
        raise ValueError("Funding can only be applied to user accounts")

    if system_account is None:
        raise ValueError(
            "System funding account EXTERNAL_FUNDING not found"
        )

    if system_account.account_type != "SYSTEM":
        raise ValueError("EXTERNAL_FUNDING must be a system account")

    # The funding event and both ledger rows must commit atomically as one accounting event.
    transaction = LedgerTransaction(
        reference=reference,
        status=TransactionStatus.COMPLETED.value,
    )

    db.add(transaction)

    # Flush allocates the transaction ID without transferring commit ownership to the service.
    db.flush()

    # This debit records the customer-side increase under the debit-minus-credit balance convention.
    customer_entry = LedgerEntry(
        transaction_id=transaction.id,
        account_id=customer_account.id,
        asset_id=registered_asset.id,
        debit=amount,
        credit=Decimal("0"),
    )

    # The offsetting system credit preserves double-entry balance for externally sourced funds.
    system_entry = LedgerEntry(
        transaction_id=transaction.id,
        account_id=system_account.id,
        asset_id=registered_asset.id,
        debit=Decimal("0"),
        credit=amount,
    )

    db.add_all([customer_entry, system_entry])

    # Validate persistence constraints before the caller decides whether to commit.
    db.flush()

    _assert_transaction_balanced(db, transaction.id)

    return transaction
