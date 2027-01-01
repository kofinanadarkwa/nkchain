"""PostgreSQL timeout atomicity tests."""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.database.test_connection import TestSessionLocal
from app.models import Account, Asset, LedgerEntry, LedgerTransaction, User


def test_statement_timeout_rolls_back_partial_ledger_transaction(db):
    user = User(username="statement_timeout_customer")
    db.add(user)
    db.flush()
    account = Account(user_id=user.id, account_type="USER")
    asset = Asset(
        symbol="TIMEUSD",
        name="Timeout USD",
        decimal_places=2,
        is_active=True,
    )
    db.add_all([account, asset])
    db.commit()
    db.refresh(account)
    db.refresh(asset)

    session = TestSessionLocal()
    reference = "statement-timeout-atomicity-001"
    try:
        transaction = LedgerTransaction(
            reference=reference,
            status="COMPLETED",
        )
        session.add(transaction)
        session.flush()
        session.add(LedgerEntry(
            transaction_id=transaction.id,
            account_id=account.id,
            asset_id=asset.id,
            debit=Decimal("1.00"),
            credit=Decimal("0"),
        ))
        session.flush()

        session.execute(text("SET LOCAL statement_timeout = '20ms'"))
        with pytest.raises(DBAPIError):
            session.execute(text("SELECT pg_sleep(0.1)"))
        session.rollback()
    finally:
        session.close()

    verifier = TestSessionLocal()
    try:
        assert verifier.query(LedgerTransaction).filter_by(
            reference=reference
        ).count() == 0
        assert verifier.query(LedgerEntry).filter_by(
            account_id=account.id,
            asset_id=asset.id,
        ).count() == 0
    finally:
        verifier.close()
