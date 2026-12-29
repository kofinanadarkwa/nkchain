# NKCHAIN FILE SUMMARY
# Purpose: Initial schema alignment and append-only ledger migration.
# Why this file matters: introspection and additive changes preserve existing rows while installing a database-level control against rewriting ledger history.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Additive schema alignment for existing installs and fresh databases.

Revision ID: 20261227_0001
Revises:

The first migration intentionally introspects existing tables rather than
assuming an empty database. Existing customer and ledger rows are preserved;
missing base tables are created, and only new nullable/defaulted columns are
added to already-existing tables.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261227_0001"
down_revision = None
branch_labels = None
depends_on = None


# Introspects the existing schema, creates missing base structures and adds required compatibility fields and ledger protections without discarding existing rows. This establishes the first explicit, data-preserving migration baseline.
def upgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    # Create missing tables without dropping or rebuilding existing data.
    from app.database.connection import Base
    from app import models  # noqa: F401
    Base.metadata.create_all(bind=bind, checkfirst=True)

    inspector = inspect(bind)
    user_columns = {c["name"] for c in inspector.get_columns("users")}
    if "password_hash" not in user_columns:
        op.add_column("users", sa.Column("password_hash", sa.String(255), nullable=True))
    if "role" not in user_columns:
        op.add_column("users", sa.Column("role", sa.String(20), nullable=False,
                                         server_default="CUSTOMER"))
    if "is_verified" not in user_columns:
        op.add_column("users", sa.Column("is_verified", sa.Boolean(), nullable=False,
                                         server_default=sa.false()))

    transaction_columns = {c["name"] for c in inspect(bind).get_columns("ledger_transactions")}
    if "request_hash" not in transaction_columns:
        op.add_column("ledger_transactions", sa.Column("request_hash", sa.String(64), nullable=True))
    if "reversal_of_id" not in transaction_columns:
        op.add_column(
            "ledger_transactions",
            sa.Column("reversal_of_id", sa.Integer(),
                      sa.ForeignKey("ledger_transactions.id"), nullable=True),
        )
    existing_constraints = {
        item["name"] for item in inspect(bind).get_unique_constraints("ledger_transactions")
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


# Reverses only the schema changes introduced by this revision where safe. Keeping downgrade logic explicit supports controlled rollback while avoiding unintended deletion of pre-existing financial data.
def downgrade():
    # The trigger can be removed safely. Data columns are retained deliberately:
    # dropping credential/authorization data during downgrade risks account lockout.
    op.execute("DROP TRIGGER IF EXISTS trg_ledger_entries_append_only ON ledger_entries")
    op.execute("DROP FUNCTION IF EXISTS nkchain_reject_ledger_entry_mutation()")
