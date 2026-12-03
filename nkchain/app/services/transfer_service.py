"""
This file manages application-level coordination for wallet-to-wallet transfers

"""

from decimal import Decimal
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.ledger.transaction import LedgerTransaction
from app.services.ledger_service import create_transfer
from app.services.wallet_service import (get_wallet_or_raise, validate_wallet_asset)


def transfer_funds(
        
    db: Session,
    sender_wallet_id: int,
    receiver_wallet_id: int,
    asset: str,
    amount: Decimal,
    reference: str | None = None,

) -> LedgerTransaction:
    
    """
    This block validates and coordinates a transfer without committing the session.

    The caller owns the database transaction and must commit or roll back.

    The ledger accounting and the sender's balance check remain in ledger_service.
    """
    if sender_wallet_id == receiver_wallet_id:
        raise ValueError("Sender and receiver wallets must be different")

    normalized_asset = asset.strip().upper()

    sender_wallet = get_wallet_or_raise(

        db=db,
        wallet_id=sender_wallet_id,
        wallet_role="Sender",

    )

    receiver_wallet = get_wallet_or_raise(
        db = db,
        wallet_id = receiver_wallet_id,
        wallet_role ="Receiver",
    )

    validate_wallet_asset(sender_wallet, normalized_asset, "sender")
    validate_wallet_asset(receiver_wallet, normalized_asset, "receiver")

    # The below line must use the caller's idempotency reference, or generate one when absent.
    transaction_reference = reference or f"transfer-{uuid4()}"

    """
    The create_transfer function performs the balance check and creates the balanced
    debit and credit entries. It deliberately does not commit the transaction.
    """
    return create_transfer(

        db = db,
        reference = transaction_reference,
        sender_wallet_id = sender_wallet.id,
        receiver_wallet_id = receiver_wallet.id,
        asset = normalized_asset,
        amount = amount,
        
    )
