# NKCHAIN FILE SUMMARY
# Purpose: Safely initialize a fresh, disposable PostgreSQL environment.
# Why this file matters: validates environment isolation and database identity before applying versioned migrations, then verifies the resulting schema without dropping or recreating anything.

"""Validate and initialize a fresh NKChain demo database.

Run from the repository root with:
    python -m scripts.setup_fresh_environment

The target database must already exist and be named "nkchain_demo" or start
with "nkchain_demo_".
This utility never creates, drops, truncates, or resets a database. It only
runs Alembic when the target has no application tables. A database already
at the current migration head is checked read-only.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "accounts",
    "alembic_version",
    "assets",
    "audit_logs",
    "ledger_entries",
    "ledger_transactions",
    "password_reset_requests",
    "rate_limit_buckets",
    "revoked_tokens",
    "users",
}
PROTECTED_DATABASE_NAMES = {"nkchain", "nkchain_test"}


def _database_url(name: str) -> URL:
    """Parse and validate a PostgreSQL URL without displaying credentials."""
    raw_url = os.getenv(name)
    if not raw_url:
        raise ValueError(f"{name} is not configured.")
    url = make_url(raw_url)
    if not url.drivername.startswith("postgresql"):
        raise ValueError(f"{name} must use a PostgreSQL driver.")
    if not url.database:
        raise ValueError(f"{name} must specify a database name.")
    return url


def _same_database(left: URL, right: URL) -> bool:
    """Reject a target that reuses the test database name."""
    # Database names must differ even when URLs point at different host aliases.
    # This conservative rule prevents accidental reuse of the test DB name.
    return left.database == right.database


def _migration_heads() -> set[str]:
    """Read the repository's Alembic heads without opening a DB connection."""
    config = Config(str(REPOSITORY_ROOT / "alembic.ini"))
    config.set_main_option(
        "script_location", str(REPOSITORY_ROOT / "migrations")
    )
    return set(ScriptDirectory.from_config(config).get_heads())


def _database_state(
    engine,
) -> tuple[str, str, str | None, int | None, set[str], set[str], set[str]]:
    """Read server identity and tables across all non-system schemas."""
    with engine.connect() as connection:
        identity = connection.execute(
            text(
                "SELECT current_database(), current_user, "
                "inet_server_addr()::text, inet_server_port()"
            )
        ).one()
        user_tables = {
            f"{schema}.{table}"
            for schema, table in connection.execute(
                text(
                    "SELECT table_schema, table_name "
                    "FROM information_schema.tables "
                    "WHERE table_type = 'BASE TABLE' "
                    "AND table_schema NOT IN ('pg_catalog', 'information_schema')"
                )
            )
        }

    inspector = inspect(engine)
    public_tables = set(inspector.get_table_names(schema="public"))
    revisions: set[str] = set()

    if "alembic_version" in public_tables:
        with engine.connect() as connection:
            revisions = set(
                connection.execute(
                    text("SELECT version_num FROM public.alembic_version")
                ).scalars()
            )

    database_name, database_user, server_address, server_port = identity
    return (
        database_name,
        database_user,
        server_address,
        server_port,
        user_tables,
        public_tables,
        revisions,
    )


def _verify_schema(engine, expected_heads: set[str]) -> None:
    """Require all expected tables and exactly the repository's Alembic head."""
    inspector = inspect(engine)
    actual_tables = set(inspector.get_table_names(schema="public"))
    missing_tables = EXPECTED_TABLES - actual_tables
    if missing_tables:
        raise RuntimeError(
            "Schema verification failed; missing tables: "
            + ", ".join(sorted(missing_tables))
        )

    with engine.connect() as connection:
        revisions = set(
            connection.execute(
                text("SELECT version_num FROM public.alembic_version")
            ).scalars()
        )

    if revisions != expected_heads:
        raise RuntimeError(
            "Migration verification failed. "
            f"Expected head(s) {sorted(expected_heads)}, "
            f"found {sorted(revisions)}."
        )


def main() -> int:
    """Check prerequisites, confirm the target, migrate only an empty DB, verify."""
    if sys.version_info < (3, 14):
        print("ERROR: NKChain requires Python 3.14 or newer.")
        return 1

    if not (REPOSITORY_ROOT / "alembic.ini").is_file():
        print("ERROR: Run this command from a valid NKChain checkout.")
        return 1

    # Preserve explicitly supplied shell variables; otherwise load the
    # repository's private .env file, just as the application does.
    load_dotenv(REPOSITORY_ROOT / ".env")

    try:
        database_url = _database_url("DATABASE_URL")
        test_database_url = _database_url("TEST_DATABASE_URL")
    except Exception as exc:
        print(f"ERROR: {exc}")
        return 1

    if _same_database(database_url, test_database_url):
        print("ERROR: DATABASE_URL and TEST_DATABASE_URL target the same database.")
        return 1

    target_name = database_url.database or ""
    if target_name.casefold() in PROTECTED_DATABASE_NAMES:
        print(f"ERROR: Refusing to initialize protected database '{target_name}'.")
        return 1
    normalized_target = target_name.casefold()
    if (
        normalized_target != "nkchain_demo"
        and not normalized_target.startswith("nkchain_demo_")
    ):
        print(
            "ERROR: The target database must be named 'nkchain_demo' "
            "or use the 'nkchain_demo_' prefix."
        )
        return 1

    jwt_secret = os.getenv("JWT_SECRET_KEY", "")
    if len(jwt_secret) < 32 or jwt_secret.startswith("replace-with-"):
        print("ERROR: Configure a non-placeholder JWT_SECRET_KEY of at least 32 characters.")
        return 1

    expected_heads = _migration_heads()
    if len(expected_heads) != 1:
        print(
            "ERROR: Expected exactly one Alembic head; "
            f"found {sorted(expected_heads)}."
        )
        return 1

    print("NKChain fresh-environment safety checks")
    print(f"  Repository: {REPOSITORY_ROOT}")
    print(f"  Target database: {target_name}")
    print(f"  PostgreSQL host: {database_url.host or '(driver default)'}")
    print(f"  PostgreSQL port: {database_url.port or '(driver default)'}")
    print(f"  Test database: {test_database_url.database}")
    print(f"  Required migration head: {next(iter(expected_heads))}")
    print()
    print("This utility will never create, drop, truncate or reset a database.")
    confirmation = input(
        f"Type the target database name '{target_name}' to continue: "
    ).strip()
    if confirmation != target_name:
        print("Cancelled; no database changes were made.")
        return 1

    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        try:
            (
                actual_name,
                database_user,
                server_address,
                server_port,
                all_user_tables,
                public_tables,
                revisions,
            ) = _database_state(engine)
        except SQLAlchemyError as exc:
            print(f"ERROR: Could not connect to the configured database: {exc}")
            return 1

        # Validate the server-reported identity rather than trusting the URL
        # alone. Never print the URL because it may contain credentials.
        if actual_name != target_name:
            print(
                "ERROR: PostgreSQL connected to database "
                f"'{actual_name}', but DATABASE_URL names '{target_name}'."
            )
            return 1
        if database_url.username and database_user != database_url.username:
            print(
                "ERROR: PostgreSQL authenticated as a different user than "
                "the one specified in DATABASE_URL."
            )
            return 1
        expected_port = database_url.port or 5432
        if server_port is not None and server_port != expected_port:
            print(
                f"ERROR: Connected to PostgreSQL port {server_port}, "
                f"but DATABASE_URL specifies {expected_port}."
            )
            return 1

        print(
            f"Connected as {database_user} to {actual_name} "
            f"at {server_address or '(local socket)'}:{server_port}."
        )

        if not all_user_tables:
            print("The target has no user tables in any schema; applying Alembic migrations.")
            environment = os.environ.copy()
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=REPOSITORY_ROOT,
                env=environment,
                check=True,
            )
        elif (
            EXPECTED_TABLES.issubset(public_tables)
            and revisions == expected_heads
        ):
            print(
                "The target already has the complete schema at the current "
                "Alembic head. No migrations or data changes are necessary."
            )
        else:
            print(
                "ERROR: The target is not empty and is not a fully initialized "
                "NKChain database at the current migration head."
            )
            print(f"  Existing user tables: {sorted(all_user_tables)}")
            print(f"  Recorded migration revision(s): {sorted(revisions)}")
            print("No migrations or other database changes were attempted.")
            return 1

        _verify_schema(engine, expected_heads)
        print()
        print("SUCCESS: NKChain database schema verified.")
        print(f"  Database: {actual_name}")
        print(f"  Alembic head: {next(iter(expected_heads))}")
        print(f"  Verified tables: {len(EXPECTED_TABLES)}")
        print("Next: provision the administrator and start the API.")
        return 0

    except subprocess.CalledProcessError as exc:
        print(
            "ERROR: Alembic migration command failed "
            f"with exit code {exc.returncode}. No database was dropped or reset."
        )
        return exc.returncode or 1
    except (SQLAlchemyError, RuntimeError) as exc:
        print(f"ERROR: {exc}")
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
