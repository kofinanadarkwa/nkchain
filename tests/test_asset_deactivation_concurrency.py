"""PostgreSQL row-lock ordering for asset deactivation and posting."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
import time
from decimal import Decimal

from app.database.test_connection import TestSessionLocal
from app.database.initialization import initialize_system_accounts
from app.models import Account, Asset, LedgerTransaction, User
from app.services.asset_service import get_active_asset, register_asset, set_asset_active
from app.services.ledger_service import fund_account


def test_asset_deactivation_waits_for_inflight_funding_posting(db):
    initialize_system_accounts(db)
    asset = register_asset(db, "LOCKUSD", "Lock USD", 2)
    customer = User(username="asset_lock_customer")
    db.add(customer)
    db.commit()
    account = Account(user_id=customer.id, account_type="USER")
    db.add(account)
    db.commit()
    account_id = account.id

    lock_acquired = Barrier(2)
    deactivation_started = Event()

    def post_while_holding_asset_lock():
        session = TestSessionLocal()
        try:
            get_active_asset(session, "LOCKUSD")
            lock_acquired.wait(timeout=5)
            assert deactivation_started.wait(timeout=5)
            # Give the competing UPDATE/SELECT FOR UPDATE a chance to block
            # behind the asset row lock already held by this transaction.
            time.sleep(0.2)
            transaction = fund_account(
                session, account_id, "LOCKUSD", Decimal("5.00"),
                "asset-lock-funding-001",
            )
            session.commit()
            return transaction.id
        finally:
            session.close()

    def deactivate():
        lock_acquired.wait(timeout=5)
        session = TestSessionLocal()
        try:
            deactivation_started.set()
            set_asset_active(session, "LOCKUSD", False)
            session.commit()
            return True
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        posting = executor.submit(post_while_holding_asset_lock)
        deactivation = executor.submit(deactivate)
        transaction_id = posting.result(timeout=15)
        assert deactivation.result(timeout=15) is True

    db.expire_all()
    assert db.query(Asset).filter_by(symbol="LOCKUSD").one().is_active is False
    assert db.query(LedgerTransaction).filter_by(id=transaction_id).one().status == "COMPLETED"
