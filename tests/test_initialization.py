# NKCHAIN FILE SUMMARY
# Purpose: System-account initialization tests.
# Why this file matters: ensures startup can safely reuse the reserved account and does not commit outside its caller's transaction.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

from app.models import Account
from app.database.initialization import initialize_system_accounts


# Verifies startup initialization creates the required EXTERNAL_FUNDING system account when it is absent.
def test_initialize_creates_external_funding_account(db):
    initialize_system_accounts(db)

    account = (
        db.query(Account)
        .filter(Account.code == "EXTERNAL_FUNDING")
        .first()
    )

    assert account is not None
    assert account.account_type == "SYSTEM"
    assert account.user_id is None
    assert account.code == "EXTERNAL_FUNDING"

# Verifies repeated initialization is idempotent and does not create a second system account for the same purpose.
def test_initialize_does_not_create_duplicate_system_accounts(db):
    # First initialization creates the required system account.
    initialize_system_accounts(db)

    # Second initialization should recognize the existing account.
    initialize_system_accounts(db)

    accounts = (
        db.query(Account)
        .filter(Account.code == "EXTERNAL_FUNDING")
        .all()
    )

    # A unique system-account code must identify exactly one account.
    assert len(accounts) == 1
"""
System-account initialization may be called whenever the application starts.

We need repeated initialization to be safe because creating duplicate accounting accounts could undermine the consistency of financial records.
"""


"""
Tests for NKChain's system-account initialization.

System-account initialization may be called whenever the application starts.

Repeated initialization must be safe because duplicate accounting
accounts could undermine the consistency of financial records.

These tests also verify that initialization respects the caller's
transaction boundary.
"""

from app.models import Account
from app.database.initialization import initialize_system_accounts


def test_initialize_creates_external_funding_account(db):
    initialize_system_accounts(db)

    account = (
        db.query(Account)
        .filter(Account.code == "EXTERNAL_FUNDING")
        .first()
    )

    assert account is not None
    assert account.account_type == "SYSTEM"
    assert account.user_id is None
    assert account.code == "EXTERNAL_FUNDING"


def test_initialize_does_not_create_duplicate_system_accounts(db):
    # First initialization creates the required system account.
    initialize_system_accounts(db)

    # Second initialization should recognize the existing account.
    initialize_system_accounts(db)

    accounts = (
        db.query(Account)
        .filter(Account.code == "EXTERNAL_FUNDING")
        .all()
    )

    # A unique system-account code must identify exactly one account.
    assert len(accounts) == 1


# Verifies initialization flushes its work but leaves commit or rollback to the caller, preserving transaction composition.
def test_initialize_does_not_commit_transaction(db):
    initialize_system_accounts(db)

    # Initialization must leave transaction ownership to its caller.
    assert db.in_transaction()
