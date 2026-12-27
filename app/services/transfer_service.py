"""
Coordinates transfer requests and retry safety.

The ledger service owns financial validation and postings. This layer
owns request identity so a client retry after a lost response cannot
create a second movement of funds.
"""

import hashlib
import json
from decimal import Decimal
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.ledger.transaction import LedgerTransaction
from app.services.ledger_service import create_transfer


def _request_fingerprint(
    sender_account_id: int,
    receiver_account_id: int,
    asset: str,
    amount: Decimal,
) -> str:
    """Hash the normalized business payload to detect key reuse with changed data."""
    amount_text = format(amount, "f")
    if "." in amount_text:
        amount_text = amount_text.rstrip("0").rstrip(".")
    canonical = json.dumps(
        {
            "sender_account_id": sender_account_id,
            "receiver_account_id": receiver_account_id,
            "asset": asset.strip().upper(),
            "amount": amount_text,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def transfer_funds(
    db: Session,
    sender_account_id: int,
    receiver_account_id: int,
    asset: str,
    amount: Decimal,
    reference: str | None = None,
) -> LedgerTransaction:
    """
    Create a transfer once for a caller-supplied reference.

    A missing reference retains compatibility for internal callers, but
    public API requests should require one because a generated key cannot
    be reused after a client loses the response.
    """
    transaction_reference = (
        reference.strip() if reference is not None else f"transfer-{uuid4()}"
    )
    if not transaction_reference:
        raise ValueError("Transaction reference cannot be empty")
    if len(transaction_reference) > 100:
        raise ValueError("Transaction reference cannot exceed 100 characters")

    fingerprint = _request_fingerprint(
        sender_account_id, receiver_account_id, asset, amount
    )

    existing = (
        db.query(LedgerTransaction)
        .filter(LedgerTransaction.reference == transaction_reference)
        .first()
    )
    if existing is not None:
        if existing.request_hash is None or existing.request_hash != fingerprint:
            raise ValueError(
                "Idempotency reference has already been used for a different request"
            )
        return existing

    transaction = create_transfer(
        db=db,
        reference=transaction_reference,
        sender_account_id=sender_account_id,
        receiver_account_id=receiver_account_id,
        asset=asset,
        amount=amount,
    )
    transaction.request_hash = fingerprint
    db.flush()
    return transaction
