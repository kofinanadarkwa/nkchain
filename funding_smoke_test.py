# NKCHAIN FILE SUMMARY
# Purpose: Development-only smoke test for the internal funding service.
# Why this file matters: requires explicit development-environment and database opt-ins before any write can occur.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Development-only internal funding smoke test.

This helper is restricted to the dedicated nkchain_demo PostgreSQL database.
It requires both NKCHAIN_ENV=development and
NKCHAIN_ENABLE_FUNDING_SMOKE_TEST=true, plus interactive database-name
confirmation. It refuses application, test and arbitrary databases.

It does not create or simulate an external deposit. The fixed reference is
checked before posting so rerunning cannot create a second funding event.
"""

import os
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.engine import make_url

ACCOUNT_ID = 2
ASSET_SYMBOL = "ADMINTEST"
FUNDING_AMOUNT = Decimal("100")
FUNDING_REFERENCE = "FUNDING-SMOKE-001"


def _validated_database_name(
    database_url: str | None,
    environment: str | None,
    opt_in: str | None,
) -> str:
    """Fail closed unless the helper is explicitly enabled for nkchain_demo."""
    if (environment or "").strip().casefold() != "development":
        raise ValueError("NKCHAIN_ENV must be explicitly set to 'development'.")
    if (opt_in or "").strip().casefold() != "true":
        raise ValueError(
            "Set NKCHAIN_ENABLE_FUNDING_SMOKE_TEST=true to explicitly enable this write test."
        )
    if not database_url:
        raise ValueError("DATABASE_URL is not configured.")

    try:
        url = make_url(database_url)
    except Exception:
        raise ValueError("DATABASE_URL is not a valid PostgreSQL URL.") from None

    if not url.drivername.startswith("postgresql"):
        raise ValueError("The funding smoke test requires a PostgreSQL database.")
    if url.database != "nkchain_demo":
        raise ValueError(
            "The funding smoke test is restricted to the dedicated 'nkchain_demo' database."
        )
    return url.database


def main() -> int:
    """Run only after environment, database and operator confirmations pass."""
    try:
        target_database = _validated_database_name(
            os.getenv("DATABASE_URL"),
            os.getenv("NKCHAIN_ENV"),
            os.getenv("NKCHAIN_ENABLE_FUNDING_SMOKE_TEST"),
        )
    except ValueError as exc:
        print(f"ERROR: {exc}")
        return 1

    print("NKChain development funding smoke test")
    print(f"  Target database: {target_database}")
    print("  This writes a real internal ledger transaction.")
    confirmation = input(
        f"Type '{target_database}' to confirm this development database: "
    ).strip()
    if confirmation != target_database:
        print("Cancelled; no funding was posted.")
        return 1

    # Import database and service modules only after all opt-in checks pass.
    from app.database.connection import SessionLocal
    from app.models.ledger.transaction import LedgerTransaction
    from app.services.asset_service import get_asset_by_symbol
    from app.services.ledger_service import fund_account, get_account_balance

    db = SessionLocal()
    try:
        # Verify the server-reported database identity before any lookup or write.
        actual_database = db.execute(text("SELECT current_database()")).scalar_one()
        if actual_database != target_database:
            print(
                "ERROR: PostgreSQL connected to a different database than the "
                "explicitly approved development target. No funding was posted."
            )
            return 1

        existing = (
            db.query(LedgerTransaction)
            .filter(LedgerTransaction.reference == FUNDING_REFERENCE)
            .first()
        )
        if existing is not None:
            print(
                f"ERROR: Reference {FUNDING_REFERENCE!r} already exists "
                f"(transaction ID {existing.id}). Refusing to fund twice."
            )
            return 1

        asset = get_asset_by_symbol(db, ASSET_SYMBOL)
        if not asset.is_active:
            print(f"ERROR: Asset {ASSET_SYMBOL} is inactive; no funding was posted.")
            return 1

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
        return 0

    except Exception as exc:
        db.rollback()
        # Avoid echoing driver exceptions that may contain connection details.
        print(
            "ERROR: Funding smoke test failed; the transaction was rolled back "
            f"where possible ({type(exc).__name__})."
        )
        return 1

    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
