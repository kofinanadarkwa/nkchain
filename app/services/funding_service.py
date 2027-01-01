# NKCHAIN FILE SUMMARY
# Purpose: Administrator funding request identity and idempotency orchestration.
# Why this file matters: a lost API response must not cause the same initial customer credit to be posted twice.
# Keep financial debit/credit construction in ledger_service; this module owns reference identity.

"""Administrator-triggered funding request identity and retry safety.

The ledger service owns the accounting postings. This service serializes
references and makes funding retries safe when an API response is lost.
"""
import hashlib
import json
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.ledger.transaction import LedgerTransaction
from app.services.ledger_service import fund_account


# Produces a canonical hash of the target account, normalized asset and exact amount. The hash distinguishes a safe retry from an attempt to reuse a reference for a different credit.
def _funding_fingerprint(account_id: int, asset: str, amount: Decimal) -> str:
    amount_text = format(amount, "f")
    if "." in amount_text:
        amount_text = amount_text.rstrip("0").rstrip(".")
    canonical = json.dumps(
        {
            "account_id": account_id,
            "asset": asset.strip().upper(),
            "amount": amount_text,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def fund_user_account(
    db: Session,
    account_id: int,
    asset: str,
    amount: Decimal,
    reference: str,
) -> LedgerTransaction:
    """Post one administrator-requested funding event per stable reference."""
    transaction_reference = reference.strip()
    if not transaction_reference:
        raise ValueError("Funding reference cannot be empty")
    if len(transaction_reference) > 100:
        raise ValueError("Funding reference cannot exceed 100 characters")

    fingerprint = _funding_fingerprint(account_id, asset, amount)
    lock_key = int.from_bytes(
        hashlib.sha256(
            f"nkchain:funding:{transaction_reference}".encode("utf-8")
        ).digest()[:8],
        byteorder="big",
        signed=True,
    )
    # Serialize concurrent submissions sharing this funding reference before checking whether it already exists.
    db.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": lock_key},
    )

    existing = (
        db.query(LedgerTransaction)
        .filter(LedgerTransaction.reference == transaction_reference)
        .first()
    )
    if existing is not None:
        if existing.request_hash != fingerprint:
            raise ValueError(
                "Funding reference has already been used for a different request"
            )
        return existing

    # Delegate all posting construction, asset precision and account-type checks to the existing ledger service.
    transaction = fund_account(
        db=db,
        account_id=account_id,
        asset=asset,
        amount=amount,
        reference=transaction_reference,
    )
    transaction.request_hash = fingerprint
    db.flush()
    return transaction
