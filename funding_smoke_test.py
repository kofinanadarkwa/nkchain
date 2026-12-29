# NKCHAIN FILE SUMMARY
# Purpose: Development smoke test for the internal funding service.
# Why this file matters: exercises a controlled ledger workflow without implying funding is a public API or external payment rail.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""
Development-only smoke test for NKChain's ledger funding service.

This script exercises the existing fund_account() service against the
DATABASE_URL configured for the current environment. It does not create
or simulate an external deposit and must never be used against production.

The fixed reference is checked before posting so rerunning this script
cannot accidentally create a second funding event.
"""

from decimal import Decimal

from sqlalchemy.exc import SQLAlchemyError

from app.database.connection import SessionLocal
from app.models.ledger.transaction import LedgerTransaction
from app.services.asset_service import get_asset_by_symbol
from app.services.ledger_service import fund_account, get_account_balance


ACCOUNT_ID = 2
ASSET_SYMBOL = "ADMINTEST"
FUNDING_AMOUNT = Decimal("100")
FUNDING_REFERENCE = "FUNDING-SMOKE-001"


# Runs a development-only funding smoke test using the configured application database, checking for the fixed reference before posting and rolling back or closing its session safely. It validates the internal funding path without pretending to simulate a real external deposit.
def main() -> None:
    db = SessionLocal()

    try:
        # A funding reference is unique. Refuse to post again if it already exists.
        existing = (
            db.query(LedgerTransaction)
            .filter(LedgerTransaction.reference == FUNDING_REFERENCE)
            .first()
        )
        if existing is not None:
            raise RuntimeError(
                f"Reference {FUNDING_REFERENCE!r} already exists "
                f"(transaction ID {existing.id}). Refusing to fund twice."
            )

        # Confirm the asset is registered and active before attempting funding.
        asset = get_asset_by_symbol(db, ASSET_SYMBOL)
        if not asset.is_active:
            raise RuntimeError(
                f"Asset {ASSET_SYMBOL} is inactive; no funding was posted."
            )

        transaction = fund_account(
            db=db,
            account_id=ACCOUNT_ID,
            asset=ASSET_SYMBOL,
            amount=FUNDING_AMOUNT,
            reference=FUNDING_REFERENCE,
        )

        # The service deliberately leaves commit ownership to this script.
        db.commit()

        balance = get_account_balance(
            db=db,
            account_id=ACCOUNT_ID,
            asset=ASSET_SYMBOL,
        )

        print("Funding transaction committed.")
        print(f"Transaction ID: {transaction.id}")
        print(f"Reference: {FUNDING_REFERENCE}")
        print(f"Account ID: {ACCOUNT_ID}")
        print(f"Asset: {ASSET_SYMBOL}")
        print(f"Funding amount: {FUNDING_AMOUNT}")
        print(f"Account balance after funding: {balance}")

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


if __name__ == "__main__":
    main()
