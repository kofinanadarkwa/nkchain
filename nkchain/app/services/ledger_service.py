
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

    # Validate the transaction reference.
    if not reference or not reference.strip():
        raise ValueError("Transaction reference cannot be empty")

    reference = reference.strip()

    # Prevent an account from transferring funds to itself.
    if sender_account_id == receiver_account_id:
        raise ValueError("Sender and receiver accounts must be different")

    # Resolve the asset through the database-backed Asset Registry.
    # New transactions can only use registered, active assets.
    registered_asset = get_active_asset(db, asset)

    # Enforce the precision and amount rules defined for this asset.
    validate_asset_amount(registered_asset, amount)

    # Lock both account records in a consistent order.
    locked_accounts = (
        db.query(Account)
        .filter(
            Account.id.in_([sender_account_id, receiver_account_id])
        )
        .order_by(Account.id)
        .with_for_update()
        .all()
    )

    # Create a lookup so we can verify that both accounts exist.
    accounts_by_id = {
        account.id: account for account in locked_accounts
    }

    sender_account = accounts_by_id.get(sender_account_id)
    receiver_account = accounts_by_id.get(receiver_account_id)

    if sender_account is None:
        raise ValueError("Sender account not found")

    if receiver_account is None:
        raise ValueError("Receiver account not found")

    # Ordinary transfers are restricted to customer-owned accounts.
    # System accounts must be accessed through dedicated financial operations.
    if sender_account.account_type != "USER":
        raise ValueError("Transfers can only originate from user accounts")

    if receiver_account.account_type != "USER":
        raise ValueError("Transfers can only be sent to user accounts")

    # Calculate the sender's available balance from the ledger.
    sender_balance = get_account_balance(
        db=db,
        account_id=sender_account_id,
        asset=registered_asset.symbol,
    )

    if sender_balance < amount:
        raise ValueError("Insufficient funds for transfer")

    # Create the transaction record.
    transaction = LedgerTransaction(
        reference=reference,
        status=TransactionStatus.COMPLETED.value,
    )

    db.add(transaction)

    # Obtain the transaction ID without committing the database transaction.
    db.flush()

    # Credit the sender's account, reducing their balance.
    sender_entry = LedgerEntry(
        transaction_id=transaction.id,
        account_id=sender_account_id,
        asset_id=registered_asset.id,
        debit=Decimal("0"),
        credit=amount,
    )

    # Debit the receiver's account, increasing their balance.
    receiver_entry = LedgerEntry(
        transaction_id=transaction.id,
        account_id=receiver_account_id,
        asset_id=registered_asset.id,
        debit=amount,
        credit=Decimal("0"),
    )

    db.add_all([sender_entry, receiver_entry])

    # Flush both entries so database constraints are checked.
    db.flush()

    # Verify that the transaction's entries balance.
    total_debits, total_credits = (
        db.query(
            func.coalesce(func.sum(LedgerEntry.debit), Decimal("0")),
            func.coalesce(func.sum(LedgerEntry.credit), Decimal("0")),
        )
        .filter(
            LedgerEntry.transaction_id == transaction.id
        )
        .one()
    )

    if total_debits != total_credits:
        raise ValueError("Ledger transaction is not balanced")

    return transaction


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

    # Resolve the asset without requiring it to be active.
    registered_asset = get_asset_by_symbol(db, asset)

    # Calculate total debits for this account and asset.
    total_debits = (
        db.query(func.coalesce(func.sum(LedgerEntry.debit), 0))
        .filter(
            LedgerEntry.account_id == account_id,
            LedgerEntry.asset_id == registered_asset.id,
        )
        .scalar()
    )

    # Calculate total credits for this account and asset.
    total_credits = (
        db.query(func.coalesce(func.sum(LedgerEntry.credit), 0))
        .filter(
            LedgerEntry.account_id == account_id,
            LedgerEntry.asset_id == registered_asset.id,
        )
        .scalar()
    )

    # Calculate the account balance.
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

    # Validate the transaction reference.
    if not reference or not reference.strip():
        raise ValueError("Transaction reference cannot be empty")

    reference = reference.strip()

    # Resolve and validate the asset through the Asset Registry.
    registered_asset = get_active_asset(db, asset)

    validate_asset_amount(registered_asset, amount)

    # Find and lock the customer and system funding accounts.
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

    # Identify the two accounts.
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

    # Verify that the customer account exists.
    if customer_account is None:
        raise ValueError("Customer account not found")

    if customer_account.account_type != "USER":
        raise ValueError("Funding can only be applied to user accounts")

    # Verify that the system funding account exists.
    if system_account is None:
        raise ValueError(
            "System funding account EXTERNAL_FUNDING not found"
        )

    if system_account.account_type != "SYSTEM":
        raise ValueError("EXTERNAL_FUNDING must be a system account")

    # Create the funding transaction.
    transaction = LedgerTransaction(
        reference=reference,
        status=TransactionStatus.COMPLETED.value,
    )

    db.add(transaction)

    # Obtain the transaction ID without committing.
    db.flush()

    # Debit the customer's account, increasing its balance.
    customer_entry = LedgerEntry(
        transaction_id=transaction.id,
        account_id=customer_account.id,
        asset_id=registered_asset.id,
        debit=amount,
        credit=Decimal("0"),
    )

    # Credit the system funding account.
    system_entry = LedgerEntry(
        transaction_id=transaction.id,
        account_id=system_account.id,
        asset_id=registered_asset.id,
        debit=Decimal("0"),
        credit=amount,
    )

    # Add both ledger entries.
    db.add_all([customer_entry, system_entry])

    # Flush entries so database constraints are checked.
    db.flush()

    # Verify that the funding transaction balances.
    total_debits, total_credits = (
        db.query(
            func.coalesce(func.sum(LedgerEntry.debit), Decimal("0")),
            func.coalesce(func.sum(LedgerEntry.credit), Decimal("0")),
        )
        .filter(
            LedgerEntry.transaction_id == transaction.id
        )
        .one()
    )

    if total_debits != total_credits:
        raise ValueError("Ledger transaction is not balanced")

    return transaction
