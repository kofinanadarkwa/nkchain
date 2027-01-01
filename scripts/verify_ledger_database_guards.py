# NKCHAIN FILE SUMMARY
# Purpose: Verify PostgreSQL-enforced ledger immutability and transaction balancing.
# Why this file matters: exercises the real database triggers on both fresh and populated migration targets without retaining test data.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Exercise ledger database guards using rollback-only PostgreSQL transactions."""

from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError


def _require_test_database(url: str) -> None:
    database = make_url(url).database or ""
    if database != "nkchain" and not (
        database.endswith("nkchain_legacy_test")
        or database.endswith("nkchain_legacy_no_status_test")
    ):
        raise RuntimeError(
            "Refusing to run: DATABASE_URL must target nkchain or a dedicated "
            "NKChain legacy migration test database."
        )


def _expect_database_rejection(
    engine, operation, label: str, expected_error: str | None = None
) -> None:
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            operation(connection)
            connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        except DBAPIError as exc:
            transaction.rollback()
            if expected_error and expected_error not in str(exc.orig):
                raise AssertionError(
                    f"{label} failed for an unexpected reason: {exc.orig}"
                ) from exc
            return
        transaction.rollback()
    raise AssertionError(f"PostgreSQL unexpectedly allowed {label}")


def _expect_database_acceptance(engine, operation, label: str) -> None:
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            operation(connection)
            connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        except Exception:
            transaction.rollback()
            raise
        transaction.rollback()


def _seed_balanced_transaction(connection, status="COMPLETED"):
    user_id = connection.execute(
        text("""
            INSERT INTO users (username, created_at)
            VALUES ('lg-probe-' || md5(random()::text), now())
            RETURNING id
        """)
    ).scalar_one()
    first_account = connection.execute(
        text("INSERT INTO accounts (user_id, account_type) VALUES (:id, 'USER') RETURNING id"),
        {"id": user_id},
    ).scalar_one()
    second_account = connection.execute(
        text("INSERT INTO accounts (user_id, account_type) VALUES (:id, 'USER') RETURNING id"),
        {"id": user_id},
    ).scalar_one()
    asset_id = connection.execute(
        text("""
            INSERT INTO assets (symbol, name, decimal_places, is_active)
            VALUES ('LG' || upper(substr(md5(random()::text), 1, 8)),
                    'Ledger guard probe', 2, TRUE)
            RETURNING id
        """)
    ).scalar_one()
    transaction_id = connection.execute(
        text("""
            INSERT INTO ledger_transactions (reference, status, request_hash, created_at)
            VALUES ('LG-' || md5(random()::text), :status,
                    repeat('a', 64), now())
            RETURNING id
        """), {"status": status}
    ).scalar_one()
    connection.execute(
        text("""
            INSERT INTO ledger_entries
                (transaction_id, account_id, asset_id, debit, credit)
            VALUES
                (:tx, :first, :asset, 10, 0),
                (:tx, :second, :asset, 0, 10)
        """),
        {
            "tx": transaction_id,
            "first": first_account,
            "second": second_account,
            "asset": asset_id,
        },
    )
    connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    return transaction_id


def _seed_precision_entry(connection, decimals: int, side: str, amount: str):
    user_id = connection.execute(text("""
        INSERT INTO users (username, created_at)
        VALUES ('precision-' || md5(random()::text), now()) RETURNING id
    """)).scalar_one()
    account_id = connection.execute(text("""
        INSERT INTO accounts (user_id, account_type)
        VALUES (:uid, 'USER') RETURNING id
    """), {"uid": user_id}).scalar_one()
    asset_id = connection.execute(text("""
        INSERT INTO assets (symbol, name, decimal_places, is_active)
        VALUES ('P' || upper(substr(md5(random()::text), 1, 8)),
                'Precision probe', :decimals, TRUE) RETURNING id
    """), {"decimals": decimals}).scalar_one()
    tx_id = connection.execute(text("""
        INSERT INTO ledger_transactions (reference, status, created_at)
        VALUES ('PREC-' || md5(random()::text), 'COMPLETED', now()) RETURNING id
    """)).scalar_one()
    debit = amount if side == "debit" else "0"
    credit = amount if side == "credit" else "0"
    connection.execute(text("""
        INSERT INTO ledger_entries
            (transaction_id, account_id, asset_id, debit, credit)
        VALUES (:tx, :account, :asset, :debit, :credit)
    """), {"tx": tx_id, "account": account_id, "asset": asset_id,
           "debit": debit, "credit": credit})


def _seed_valid_precision_transaction(connection, decimals: int, amount: str):
    user_id = connection.execute(text("""
        INSERT INTO users (username, created_at)
        VALUES ('precision-ok-' || md5(random()::text), now()) RETURNING id
    """)).scalar_one()
    accounts = connection.execute(text("""
        INSERT INTO accounts (user_id, account_type)
        VALUES (:uid, 'USER'), (:uid, 'USER') RETURNING id
    """), {"uid": user_id}).scalars().all()
    asset_id = connection.execute(text("""
        INSERT INTO assets (symbol, name, decimal_places, is_active)
        VALUES ('V' || upper(substr(md5(random()::text), 1, 8)),
                'Precision valid', :decimals, TRUE) RETURNING id
    """), {"decimals": decimals}).scalar_one()
    tx_id = connection.execute(text("""
        INSERT INTO ledger_transactions (reference, status, created_at)
        VALUES ('VALID-' || md5(random()::text), 'COMPLETED', now()) RETURNING id
    """)).scalar_one()
    connection.execute(text("""
        INSERT INTO ledger_entries
            (transaction_id, account_id, asset_id, debit, credit)
        VALUES (:tx, :a1, :asset, :amount, 0),
               (:tx, :a2, :asset, 0, :amount)
    """), {"tx": tx_id, "a1": accounts[0], "a2": accounts[1],
           "asset": asset_id, "amount": amount})


def verify_guards(engine) -> None:
    expected_triggers = {
        ("ledger_transactions", "trg_ledger_transactions_immutable"),
        ("ledger_transactions", "trg_ledger_transactions_no_truncate"),
        ("ledger_transactions", "trg_ledger_transactions_balance_check"),
        ("ledger_entries", "trg_ledger_entries_no_truncate"),
        ("ledger_entries", "trg_ledger_entries_balance_check"),
        ("ledger_entries", "trg_ledger_entries_asset_precision"),
        ("ledger_entries", "trg_ledger_entries_append_only"),
    }
    with engine.connect() as connection:
        actual = set(connection.execute(text("""
            SELECT c.relname, t.tgname
            FROM pg_trigger t
            JOIN pg_class c ON c.oid = t.tgrelid
            WHERE NOT t.tgisinternal
        """)).all())
    missing = expected_triggers - actual
    assert not missing, f"Missing ledger database triggers: {sorted(missing)}"
    assert "ix_ledger_entries_transaction_id" in {
        item["name"] for item in inspect(engine).get_indexes("ledger_entries")
    }, "Missing transaction_id lookup index"

    def reject_transaction_update(connection):
        transaction_id = _seed_balanced_transaction(connection)
        connection.execute(
            text("UPDATE ledger_transactions SET reference = reference || '-changed' WHERE id = :id"),
            {"id": transaction_id},
        )

    def reject_transaction_delete(connection):
        transaction_id = _seed_balanced_transaction(connection)
        connection.execute(
            text("DELETE FROM ledger_transactions WHERE id = :id"),
            {"id": transaction_id},
        )

    def reject_entry_update(connection):
        transaction_id = _seed_balanced_transaction(connection)
        connection.execute(
            text("UPDATE ledger_entries SET debit = debit + 1 WHERE transaction_id = :id"),
            {"id": transaction_id},
        )

    def reject_entry_delete(connection):
        transaction_id = _seed_balanced_transaction(connection)
        connection.execute(
            text("DELETE FROM ledger_entries WHERE transaction_id = :id"),
            {"id": transaction_id},
        )

    def reject_transaction_truncate(connection):
        connection.execute(text("TRUNCATE TABLE ledger_transactions CASCADE"))

    def reject_entry_truncate(connection):
        connection.execute(text("TRUNCATE TABLE ledger_entries"))

    for operation, label, expected_error in (
        (reject_transaction_update, "ledger_transactions UPDATE",
         "ledger transaction headers are immutable"),
        (reject_transaction_delete, "ledger_transactions DELETE",
         "ledger transaction headers are immutable"),
        (reject_entry_update, "ledger_entries UPDATE",
         "ledger entries are append-only"),
        (reject_entry_delete, "ledger_entries DELETE",
         "ledger entries are append-only"),
        (reject_transaction_truncate, "ledger_transactions TRUNCATE",
         "ledger tables cannot be truncated"),
        (reject_entry_truncate, "ledger_entries TRUNCATE",
         "ledger tables cannot be truncated"),
    ):
        _expect_database_rejection(engine, operation, label, expected_error)

    def reject_cross_asset_netting(connection):
        user_id = connection.execute(
            text("""
                INSERT INTO users (username, created_at)
                VALUES ('ledger-imbalance-' || md5(random()::text), now())
                RETURNING id
            """)
        ).scalar_one()
        first_account = connection.execute(
            text("INSERT INTO accounts (user_id, account_type) VALUES (:id, 'USER') RETURNING id"),
            {"id": user_id},
        ).scalar_one()
        second_account = connection.execute(
            text("INSERT INTO accounts (user_id, account_type) VALUES (:id, 'USER') RETURNING id"),
            {"id": user_id},
        ).scalar_one()
        asset_a, asset_b = connection.execute(text("""
            INSERT INTO assets (symbol, name, decimal_places, is_active)
            VALUES
                ('LA' || upper(substr(md5(random()::text), 1, 8)), 'Ledger A', 2, TRUE),
                ('LB' || upper(substr(md5(random()::text), 1, 8)), 'Ledger B', 2, TRUE)
            RETURNING id
        """)).scalars().all()
        transaction_id = connection.execute(
            text("""
                INSERT INTO ledger_transactions (reference, status, created_at)
                VALUES ('LG-IMBALANCE-' || md5(random()::text), 'COMPLETED', now())
                RETURNING id
            """)
        ).scalar_one()
        connection.execute(text("""
            INSERT INTO ledger_entries
                (transaction_id, account_id, asset_id, debit, credit)
            VALUES
                (:tx, :first, :asset_a, 10, 0),
                (:tx, :second, :asset_b, 0, 10)
        """), {
            "tx": transaction_id,
            "first": first_account,
            "second": second_account,
            "asset_a": asset_a,
            "asset_b": asset_b,
        })

    _expect_database_rejection(
        engine,
        reject_cross_asset_netting,
        "a transaction whose assets only balance when netted together",
        "not balanced independently for every asset",
    )

    for invalid_status in ("PENDING", "FAILED"):
        _expect_database_rejection(
            engine,
            lambda connection, status=invalid_status: _seed_balanced_transaction(
                connection, status=status
            ),
            f"{invalid_status} transaction containing ledger entries",
            "cannot contain posted ledger entries",
        )

    for decimals, valid_amount, invalid_amount in (
        (0, "12", "12.1"),
        (2, "12.34", "12.345"),
        (18, "1.000000000000000001", "1.0000000000000000001"),
    ):
        _expect_database_acceptance(
            engine,
            lambda connection, d=decimals, amount=valid_amount:
                _seed_valid_precision_transaction(connection, d, amount),
            f"valid {decimals}-decimal asset amount",
        )
        for side in ("debit", "credit"):
            _expect_database_rejection(
                engine,
                lambda connection, d=decimals, s=side, amount=invalid_amount:
                    _seed_precision_entry(connection, d, s, amount),
                f"{side} over-precision amount for {decimals}-decimal asset",
                "exceeds asset precision",
            )

    def reject_unknown_transaction_status(connection):
        connection.execute(text("""
            INSERT INTO ledger_transactions (reference, status, created_at)
            VALUES ('LG-UNKNOWN-' || md5(random()::text), 'SETTLED', now())
        """))

    _expect_database_rejection(
        engine,
        reject_unknown_transaction_status,
        "a transaction with an unknown status value",
        "check_transaction_status",
    )

    def reject_completed_header_without_entries(connection):
        connection.execute(text("""
            INSERT INTO ledger_transactions (reference, status, created_at)
            VALUES ('LG-EMPTY-' || md5(random()::text), 'COMPLETED', now())
        """))

    _expect_database_rejection(
        engine,
        reject_completed_header_without_entries,
        "a completed transaction with no ledger entries",
        "must contain ledger entries",
    )

    def accept_balanced_multi_asset_transaction(connection):
        user_id = connection.execute(
            text("""
                INSERT INTO users (username, created_at)
                VALUES ('ledger-balanced-' || md5(random()::text), now())
                RETURNING id
            """)
        ).scalar_one()
        account_a = connection.execute(
            text("INSERT INTO accounts (user_id, account_type) VALUES (:id, 'USER') RETURNING id"),
            {"id": user_id},
        ).scalar_one()
        account_b = connection.execute(
            text("INSERT INTO accounts (user_id, account_type) VALUES (:id, 'USER') RETURNING id"),
            {"id": user_id},
        ).scalar_one()
        asset_a, asset_b = connection.execute(text("""
            INSERT INTO assets (symbol, name, decimal_places, is_active)
            VALUES
                ('MA' || upper(substr(md5(random()::text), 1, 8)), 'Multi A', 2, TRUE),
                ('MB' || upper(substr(md5(random()::text), 1, 8)), 'Multi B', 2, TRUE)
            RETURNING id
        """)).scalars().all()
        transaction_id = connection.execute(
            text("""
                INSERT INTO ledger_transactions (reference, status, request_hash, created_at)
                VALUES ('LG-BALANCED-' || md5(random()::text), 'COMPLETED',
                        repeat('b', 64), now())
                RETURNING id
            """)
        ).scalar_one()
        connection.execute(text("""
            INSERT INTO ledger_entries
                (transaction_id, account_id, asset_id, debit, credit)
            VALUES
                (:tx, :a1, :asset_a, 10, 0),
                (:tx, :b1, :asset_a, 0, 10),
                (:tx, :a2, :asset_b, 0, 5),
                (:tx, :b2, :asset_b, 5, 0)
        """), {
            "tx": transaction_id,
            "a1": account_a,
            "b1": account_b,
            "a2": account_a,
            "b2": account_b,
            "asset_a": asset_a,
            "asset_b": asset_b,
        })

    _expect_database_acceptance(
        engine,
        accept_balanced_multi_asset_transaction,
        "a correctly balanced multi-asset transaction",
    )


def main() -> int:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("Set DATABASE_URL to the migration test database.")
    _require_test_database(url)
    engine = create_engine(url, pool_pre_ping=True)
    try:
        verify_guards(engine)
        print("Ledger immutability, status, precision, balancing and index guards passed.")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Ledger database guard verification failed: {exc}", file=sys.stderr)
        raise
