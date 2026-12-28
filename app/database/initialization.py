# NKCHAIN FILE SUMMARY
# Purpose: Idempotent initialization of the EXTERNAL_FUNDING system account.
# Why this file matters: a stable internal counterparty is required by funding; flush-only behavior preserves caller-owned atomicity.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
This module initializes NKChain's mandatory system accounts.

System accounts represent accounting positions controlled by
NKChain rather than individual customers.

Initialization is safe to run repeatedly because existing
system accounts are checked before new ones are created.
"""

from sqlalchemy.orm import Session

from app.models import Account


def initialize_system_accounts(db: Session) -> None:
    """
    Ensures mandatory system accounts exist.

    The function receives an existing database session rather
    than creating its own. This makes it easier to test and
    allows the caller to control the session lifecycle.

    The function flushes new accounts but does not commit.
    The caller owns the transaction boundary.

    Raises:
        ValueError: If an existing EXTERNAL_FUNDING account
                    is not a SYSTEM account.
    """

    external_funding = (
        db.query(Account)
        .filter(Account.code == "EXTERNAL_FUNDING")
        .first()
    )

    if external_funding is None:
        external_funding = Account(
            account_type="SYSTEM",
            code="EXTERNAL_FUNDING",
            user_id=None,
        )

        db.add(external_funding)

        # Persist the pending insert within the current transaction.
        # The caller remains responsible for committing or rolling back.
        db.flush()

    elif external_funding.account_type != "SYSTEM":
        raise ValueError(
            "EXTERNAL_FUNDING must be a SYSTEM account"
        )
