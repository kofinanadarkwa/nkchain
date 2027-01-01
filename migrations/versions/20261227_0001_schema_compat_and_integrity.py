# NKCHAIN FILE SUMMARY
# Purpose: Initial schema alignment and append-only ledger migration.
# Why this file matters: migration-owned DDL makes fresh installs reproducible while additive introspection preserves existing customer and ledger rows.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Create the initial core schema and align supported legacy installations.

Revision ID: 20261227_0001
Revises:

This revision owns the DDL for the five foundational tables. It deliberately
does not import ORM models or inspect current application metadata. Existing
legacy tables are left in place; only missing core tables and compatibility
columns are added. Later revisions own audit, session, recovery and throttle
tables.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261227_0001"
down_revision = None
branch_labels = None
depends_on = None


# Creates only missing foundational tables with migration-owned definitions.
# Existing installations retain their original rows and table definitions;
# later compatibility steps add only columns and constraints they require.
def upgrade():
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())

    if "users" not in tables:
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("username", sa.String(50), nullable=False, unique=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )

    if "accounts" not in tables:
        op.create_table(
            "accounts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("account_type", sa.String(10), nullable=False),
            sa.Column("code", sa.String(50), nullable=True),
            sa.CheckConstraint(
                "account_type IN ('USER', 'SYSTEM')",
                name="check_account_type",
            ),
            sa.CheckConstraint(
                "(account_type = 'USER' AND user_id IS NOT NULL AND code IS NULL) "
                "OR (account_type = 'SYSTEM' AND user_id IS NULL AND code IS NOT NULL)",
                name="check_account_ownership",
            ),
            sa.UniqueConstraint("code", name="uq_accounts_code"),
        )

    if "assets" not in tables:
        op.create_table(
            "assets",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("symbol", sa.String(20), nullable=False, unique=True),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("decimal_places", sa.Integer(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.CheckConstraint(
                "decimal_places >= 0 AND decimal_places <= 18",
                name="check_asset_decimal_places",
            ),
        )

    if "ledger_transactions" not in tables:
        op.create_table(
            "ledger_transactions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("reference", sa.String(100), nullable=False, unique=True),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "status IN ('PENDING', 'COMPLETED', 'FAILED')",
                name="check_transaction_status",
            ),
        )

    if "ledger_entries" not in tables:
        op.create_table(
            "ledger_entries",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("transaction_id", sa.Integer(),
                      sa.ForeignKey("ledger_transactions.id"), nullable=False),
            sa.Column("account_id", sa.Integer(),
                      sa.ForeignKey("accounts.id"), nullable=False),
            sa.Column("asset_id", sa.Integer(),
                      sa.ForeignKey("assets.id"), nullable=False),
            sa.Column("debit", sa.Numeric(38, 18), nullable=False,
                      server_default=sa.text("0")),
            sa.Column("credit", sa.Numeric(38, 18), nullable=False,
                      server_default=sa.text("0")),
            sa.CheckConstraint(
                "debit >= 0 AND credit >= 0",
                name="check_ledger_amounts_nonnegative",
            ),
            sa.CheckConstraint(
                "(debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)",
                name="check_ledger_entry_one_side",
            ),
        )
        op.create_index(
            "ix_ledger_entries_account_asset",
            "ledger_entries",
            ["account_id", "asset_id"],
        )

    # Add fields introduced after the original legacy schema. These steps are
    # intentionally conditional because a partially upgraded installation
    # may already contain some of them.
    user_columns = {c["name"] for c in inspect(bind).get_columns("users")}
    if "password_hash" not in user_columns:
        op.add_column("users", sa.Column("password_hash", sa.String(255), nullable=True))
    if "role" not in user_columns:
        op.add_column(
            "users",
            sa.Column("role", sa.String(20), nullable=False, server_default="CUSTOMER"),
        )
    if "is_verified" not in user_columns:
        op.add_column(
            "users",
            sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        )

    transaction_columns = {
        c["name"] for c in inspect(bind).get_columns("ledger_transactions")
    }
    if "request_hash" not in transaction_columns:
        op.add_column(
            "ledger_transactions",
            sa.Column("request_hash", sa.String(64), nullable=True),
        )
    if "reversal_of_id" not in transaction_columns:
        op.add_column(
            "ledger_transactions",
            sa.Column(
                "reversal_of_id",
                sa.Integer(),
                sa.ForeignKey("ledger_transactions.id"),
                nullable=True,
            ),
        )

    existing_constraints = {
        item["name"]
        for item in inspect(bind).get_unique_constraints("ledger_transactions")
    }
    if "uq_ledger_transactions_reversal_of" not in existing_constraints:
        op.create_unique_constraint(
            "uq_ledger_transactions_reversal_of",
            "ledger_transactions",
            ["reversal_of_id"],
        )

    # Posted ledger entries are evidence, not mutable state. Corrections must
    # be represented by new compensating postings, never edits/deletions.
    op.execute("""
        CREATE OR REPLACE FUNCTION nkchain_reject_ledger_entry_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'ledger entries are append-only; post a compensating transaction';
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        DROP TRIGGER IF EXISTS trg_ledger_entries_append_only ON ledger_entries;
        CREATE TRIGGER trg_ledger_entries_append_only
        BEFORE UPDATE OR DELETE ON ledger_entries
        FOR EACH ROW EXECUTE FUNCTION nkchain_reject_ledger_entry_mutation();
    """)


# Removes only the trigger and function introduced here. The migration keeps
# data-bearing columns and all existing financial records during downgrade.
def downgrade():
    op.execute("DROP TRIGGER IF EXISTS trg_ledger_entries_append_only ON ledger_entries")
    op.execute("DROP FUNCTION IF EXISTS nkchain_reject_ledger_entry_mutation()")
