# NKCHAIN FILE SUMMARY
# Purpose: Populated legacy-schema migration verification harness.
# Why this file matters: tests preservation of IDs and ledger records through Alembic using a deliberately isolated destructive test database.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Upgrade a populated pre-hardening NKChain schema and verify data preservation."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

ROOT = Path(__file__).resolve().parents[1]
DATABASE_URL = os.getenv("LEGACY_TEST_DATABASE_URL")


# Validates that the supplied database URL points to the explicitly named legacy migration test database. This guard is essential because the harness creates and upgrades schema objects.
def require_dedicated_database(url: str) -> None:
    database = make_url(url).database or ""
    if not (
        database.endswith("nkchain_legacy_test")
        or database.endswith("nkchain_legacy_no_status_test")
        or database.endswith("nkchain_legacy_invalid_status_test")
    ):
        raise RuntimeError(
            "Refusing to run: target database must be a dedicated NKChain legacy test database."
        )


# Builds the historical pre-hardening database schema and representative legacy data. It gives the migration test a realistic starting point for verifying compatibility and data preservation.
def create_legacy_schema(
    engine,
    include_status_constraint: bool = True,
    invalid_status: bool = False,
) -> None:
    status_constraint = (
        ", CONSTRAINT check_transaction_status "
        "CHECK (status IN ('PENDING', 'COMPLETED', 'FAILED'))"
        if include_status_constraint else ""
    )
    statements = [
        """CREATE TABLE users (
            id SERIAL PRIMARY KEY,
            username VARCHAR(50) NOT NULL UNIQUE,
            is_admin BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL
        )""",
        """CREATE TABLE accounts (
            id SERIAL PRIMARY KEY,
            user_id INTEGER REFERENCES users(id),
            account_type VARCHAR(10) NOT NULL,
            code VARCHAR(50),
            CONSTRAINT check_account_type
                CHECK (account_type IN ('USER', 'SYSTEM')),
            CONSTRAINT check_account_ownership CHECK (
                (account_type = 'USER' AND user_id IS NOT NULL AND code IS NULL)
                OR
                (account_type = 'SYSTEM' AND user_id IS NULL AND code IS NOT NULL)
            ),
            CONSTRAINT uq_accounts_code UNIQUE (code)
        )""",
        """CREATE TABLE assets (
            id SERIAL PRIMARY KEY,
            symbol VARCHAR(20) NOT NULL UNIQUE,
            name VARCHAR(100) NOT NULL,
            decimal_places INTEGER NOT NULL,
            is_active BOOLEAN NOT NULL,
            CONSTRAINT check_asset_decimal_places
                CHECK (decimal_places >= 0 AND decimal_places <= 18)
        )""",
        """CREATE TABLE ledger_transactions (
            id SERIAL PRIMARY KEY,
            reference VARCHAR(100) NOT NULL UNIQUE,
            status VARCHAR(20) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL
            {status_constraint}
        )""".format(status_constraint=status_constraint),
        """CREATE TABLE ledger_entries (
            id SERIAL PRIMARY KEY,
            transaction_id INTEGER NOT NULL REFERENCES ledger_transactions(id),
            account_id INTEGER NOT NULL REFERENCES accounts(id),
            asset_id INTEGER NOT NULL REFERENCES assets(id),
            debit NUMERIC(38, 18) NOT NULL DEFAULT 0,
            credit NUMERIC(38, 18) NOT NULL DEFAULT 0,
            CONSTRAINT check_ledger_amounts_nonnegative
                CHECK (debit >= 0 AND credit >= 0),
            CONSTRAINT check_ledger_entry_one_side CHECK (
                (debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)
            )
        )""",
        "CREATE INDEX ix_ledger_entries_account_asset ON ledger_entries (account_id, asset_id)",
    ]
    with engine.begin() as connection:
        for statement in statements:
            connection.exec_driver_sql(statement)
        connection.execute(text("""
            INSERT INTO users (id, username, is_admin, created_at) VALUES
            (7, 'legacy-admin', TRUE, '2026-01-01T00:00:00Z'),
            (8, 'legacy-customer', FALSE, '2026-01-02T00:00:00Z')
        """))
        connection.execute(text("""
            INSERT INTO accounts (id, user_id, account_type, code) VALUES
            (11, 7, 'USER', NULL),
            (12, 8, 'USER', NULL),
            (13, NULL, 'SYSTEM', 'EXTERNAL_FUNDING')
        """))
        connection.execute(text("""
            INSERT INTO assets (id, symbol, name, decimal_places, is_active)
            VALUES (4, 'USDT', 'Tether USD', 6, TRUE)
        """))
        transaction_status = "SETTLED" if invalid_status else "COMPLETED"
        connection.execute(text("""
            INSERT INTO ledger_transactions (id, reference, status, created_at)
            VALUES (21, 'LEGACY-MIGRATION-SMOKE', :status,
                    '2026-01-03T00:00:00Z')
        """), {"status": transaction_status})
        connection.execute(text("""
            INSERT INTO ledger_entries
                (id, transaction_id, account_id, asset_id, debit, credit)
            VALUES
                (31, 21, 11, 4, 0, 25),
                (32, 21, 12, 4, 25, 0)
        """))
        # The fixture uses explicit historical IDs; advance each SERIAL
        # sequence so post-migration probes allocate collision-free IDs.
        for table in (
            "users", "accounts", "assets", "ledger_transactions", "ledger_entries"
        ):
            connection.execute(text(f"""
                SELECT setval(
                    pg_get_serial_sequence('{table}', 'id'),
                    COALESCE((SELECT MAX(id) FROM {table}), 1)
                )
            """))


# Configures Alembic against the isolated legacy test database and applies the migration chain. It tests the actual upgrade path rather than merely inspecting migration source.
def upgrade_database(url: str) -> None:
    # migrations/env.py reads DATABASE_URL directly from the environment.
    os.environ["DATABASE_URL"] = url
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(config, "head")


# Inspects the upgraded schema and preserved records to confirm the migration retained legacy data and installed expected constraints and columns.
def verify_migration(engine) -> None:
    inspector = inspect(engine)
    expected = {
        "users", "accounts", "assets", "ledger_transactions",
        "ledger_entries", "audit_logs", "revoked_tokens", "alembic_version",
    }
    missing = expected - set(inspector.get_table_names())
    assert not missing, f"Missing migrated tables: {sorted(missing)}"

    user_columns = {c["name"] for c in inspector.get_columns("users")}
    assert {"password_hash", "role", "is_verified", "token_version", "is_admin"} <= user_columns
    transaction_columns = {
        c["name"] for c in inspector.get_columns("ledger_transactions")
    }
    status_checks = {
        item["name"] for item in inspector.get_check_constraints("ledger_transactions")
    }
    assert "check_transaction_status" in status_checks
    assert "ix_ledger_entries_transaction_id" in {
        item["name"] for item in inspector.get_indexes("ledger_entries")
    }
    assert {"request_hash", "reversal_of_id"} <= transaction_columns

    with engine.connect() as connection:
        users = connection.execute(text("""
            SELECT id, username, is_admin, role, is_verified,
                   password_hash, token_version
            FROM users ORDER BY id
        """)).mappings().all()
        assert [r["id"] for r in users] == [7, 8]
        assert [r["username"] for r in users] == ["legacy-admin", "legacy-customer"]
        assert users[0]["is_admin"] is True and users[0]["role"] == "ADMIN"
        assert users[1]["role"] == "CUSTOMER"
        assert all(not r["is_verified"] for r in users)
        assert all(r["password_hash"] is None for r in users)
        assert all(r["token_version"] == 0 for r in users)

        assert connection.execute(text("""
            SELECT id, user_id, account_type, code FROM accounts ORDER BY id
        """)).all() == [
            (11, 7, "USER", None),
            (12, 8, "USER", None),
            (13, None, "SYSTEM", "EXTERNAL_FUNDING"),
        ]
        assert connection.execute(text("""
            SELECT id, symbol, name, decimal_places, is_active FROM assets
        """)).one() == (4, "USDT", "Tether USD", 6, True)
        assert connection.execute(text("""
            SELECT id, reference, status, request_hash, reversal_of_id
            FROM ledger_transactions
        """)).one() == (
            21, "LEGACY-MIGRATION-SMOKE", "COMPLETED", None, None
        )
        assert connection.execute(text("""
            SELECT id, transaction_id, account_id, asset_id, debit, credit
            FROM ledger_entries ORDER BY id
        """)).all() == [
            (31, 21, 11, 4, 0, 25),
            (32, 21, 12, 4, 25, 0),
        ]
        totals = connection.execute(text("""
            SELECT SUM(debit), SUM(credit)
            FROM ledger_entries WHERE transaction_id = 21
        """)).one()
        assert totals == (25, 25)

        trigger_state = connection.execute(text("""
            SELECT t.tgenabled
            FROM pg_trigger t
            JOIN pg_class c ON c.oid = t.tgrelid
            WHERE c.relname = 'ledger_entries'
              AND t.tgname = 'trg_ledger_entries_append_only'
              AND NOT t.tgisinternal
        """)).scalar_one_or_none()
        assert trigger_state in {"O", "A"}, "Append-only trigger missing or disabled"

    for statement in (
        "UPDATE ledger_entries SET debit = 1 WHERE id = 31",
        "DELETE FROM ledger_entries WHERE id = 31",
    ):
        try:
            with engine.begin() as connection:
                connection.execute(text(statement))
        except DBAPIError:
            pass
        else:
            raise AssertionError(f"Append-only trigger allowed: {statement}")

    with engine.connect() as connection:
        assert connection.execute(
            text("SELECT COUNT(*) FROM ledger_entries")
        ).scalar_one() == 2


# Coordinates database safety checks, legacy schema creation, migration execution and post-upgrade verification. It returns a process status suitable for CI and local validation.
def main() -> int:
    if not DATABASE_URL:
        raise RuntimeError("Set LEGACY_TEST_DATABASE_URL before running this script.")
    require_dedicated_database(DATABASE_URL)
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    try:
        if inspect(engine).get_table_names():
            raise RuntimeError("Legacy migration test database must be empty.")
        include_status_constraint = os.getenv(
            "LEGACY_TEST_WITH_STATUS_CONSTRAINT", "true"
        ).strip().lower() in {"1", "true", "yes"}
        invalid_status = os.getenv(
            "LEGACY_TEST_INVALID_STATUS", "false"
        ).strip().lower() in {"1", "true", "yes"}
        create_legacy_schema(
            engine,
            include_status_constraint=include_status_constraint,
            invalid_status=invalid_status,
        )
        if invalid_status:
            try:
                upgrade_database(DATABASE_URL)
            except RuntimeError as exc:
                if "invalid historical transaction statuses" not in str(exc):
                    raise
                with engine.connect() as connection:
                    assert connection.execute(text(
                        "SELECT status FROM ledger_transactions WHERE id = 21"
                    )).scalar_one() == "SETTLED"
                    assert "check_transaction_status" not in {
                        item["name"] for item in inspect(engine).get_check_constraints(
                            "ledger_transactions"
                        )
                    }
                print("Invalid legacy status was rejected without changing historical data.")
                return 0
            raise AssertionError("Migration unexpectedly accepted an invalid historical status.")
        upgrade_database(DATABASE_URL)
        verify_migration(engine)
        print("Legacy database migration passed; seeded financial records survived.")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Legacy migration test failed: {exc}", file=sys.stderr)
        raise
