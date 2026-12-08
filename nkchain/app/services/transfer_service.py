
"""
This module coordinates application-level transfer operations.

It connects the transfer request to the ledger service, which is
responsible for account locking, balance validation and ledger entries.

The transfer service does not directly manipulate account balances
or create individual debit and credit entries.
"""

from decimal import Decimal
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.ledger.transaction import LedgerTransaction
from app.services.ledger_service import create_transfer


def transfer_funds(
    db: Session,
    sender_account_id: int,
    receiver_account_id: int,
    asset: str,
    amount: Decimal,
    reference: str | None = None,
) -> LedgerTransaction:
    """
    Coordinates a transfer between two accounts.

    Args:
        db: The SQLAlchemy session supplied by the caller.
        sender_account_id: ID of the account sending funds.
        receiver_account_id: ID of the account receiving funds.
        asset: The asset being transferred, such as USDT or USDC.
        amount: The amount to transfer.
        reference: Optional caller-provided idempotency reference.

    Returns:
        The resulting LedgerTransaction.

    Important behaviour:
        - Generates a reference when the caller does not provide one.
        - Delegates financial validation and ledger creation to
          create_transfer().
        - Does not commit or roll back the database session.

    The caller owns the transaction boundary. This ensures that
    transaction creation and ledger entries can be committed or
    rolled back together as one atomic database operation.
    """

    # Generate a reference only when the caller has not supplied one.
    # A caller-provided reference must be preserved for idempotency.
    transaction_reference = (
        reference if reference is not None
        else f"transfer-{uuid4()}"
    )

    # The ledger service handles account existence, account locking,
    # asset normalization, sufficient-funds validation and balanced
    # debit/credit entry creation.
    return create_transfer(
        db=db,
        reference=transaction_reference,
        sender_account_id=sender_account_id,
        receiver_account_id=receiver_account_id,
        asset=asset,
        amount=amount,
    )
