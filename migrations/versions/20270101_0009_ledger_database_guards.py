# NKCHAIN FILE SUMMARY
# Purpose: Install database-level immutability and double-entry balancing controls.
# Why this file matters: financial invariants must remain enforced when API and service validation are bypassed.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Enforce immutable transaction headers and per-asset ledger balancing.

Revision ID: 20270101_0009
Revises: 20270101_0008
"""

from alembic import op
import sqlalchemy as sa

revision = "20270101_0009"
down_revision = "20270101_0008"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()

    # Refuse to install the invariant over historical completed postings that
    # are already invalid. Operators must reconcile these records explicitly.
    invalid_transactions = bind.execute(sa.text("""
        SELECT transaction_record.id
        FROM ledger_transactions AS transaction_record
        WHERE (
            transaction_record.status = 'COMPLETED'
            AND NOT EXISTS (
                SELECT 1
                FROM ledger_entries AS entry
                WHERE entry.transaction_id = transaction_record.id
            )
        )
        OR EXISTS (
            SELECT 1
            FROM ledger_entries AS entry
            WHERE entry.transaction_id = transaction_record.id
            GROUP BY entry.asset_id
            HAVING SUM(entry.debit) <> SUM(entry.credit)
        )
        ORDER BY transaction_record.id
        LIMIT 20
    """)).scalars().all()
    if invalid_transactions:
        raise RuntimeError(
            "Cannot install ledger balancing guards: historical transactions "
            f"require reconciliation (sample IDs: {invalid_transactions})."
        )

    op.execute("""
        CREATE OR REPLACE FUNCTION nkchain_reject_ledger_transaction_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION
                'ledger transaction headers are immutable; create a new compensating transaction';
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_ledger_transactions_immutable
        BEFORE UPDATE OR DELETE ON ledger_transactions
        FOR EACH ROW
        EXECUTE FUNCTION nkchain_reject_ledger_transaction_mutation();
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION nkchain_reject_ledger_truncate()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION
                'ledger tables cannot be truncated; preserve financial history';
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_ledger_transactions_no_truncate
        BEFORE TRUNCATE ON ledger_transactions
        FOR EACH STATEMENT
        EXECUTE FUNCTION nkchain_reject_ledger_truncate();
    """)
    op.execute("""
        CREATE TRIGGER trg_ledger_entries_no_truncate
        BEFORE TRUNCATE ON ledger_entries
        FOR EACH STATEMENT
        EXECUTE FUNCTION nkchain_reject_ledger_truncate();
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION nkchain_assert_transaction_balanced()
        RETURNS trigger AS $$
        DECLARE
            target_transaction_id INTEGER;
            target_status TEXT;
            entry_count BIGINT;
        BEGIN
            IF TG_TABLE_NAME = 'ledger_transactions' THEN
                target_transaction_id := NEW.id;
            ELSE
                target_transaction_id := NEW.transaction_id;
            END IF;

            SELECT status
            INTO target_status
            FROM ledger_transactions
            WHERE id = target_transaction_id;

            IF NOT FOUND THEN
                RETURN NULL;
            END IF;

            SELECT COUNT(*)
            INTO entry_count
            FROM ledger_entries
            WHERE transaction_id = target_transaction_id;

            IF target_status = 'COMPLETED' AND entry_count = 0 THEN
                RAISE EXCEPTION
                    'completed ledger transaction % must contain ledger entries',
                    target_transaction_id;
            END IF;

            IF EXISTS (
                SELECT 1
                FROM ledger_entries
                WHERE transaction_id = target_transaction_id
                GROUP BY asset_id
                HAVING SUM(debit) <> SUM(credit)
            ) THEN
                RAISE EXCEPTION
                    'ledger transaction % is not balanced independently for every asset',
                    target_transaction_id;
            END IF;

            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_ledger_transactions_balance_check
        AFTER INSERT ON ledger_transactions
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION nkchain_assert_transaction_balanced();
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_ledger_entries_balance_check
        AFTER INSERT ON ledger_entries
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION nkchain_assert_transaction_balanced();
    """)


def downgrade():
    op.execute("""
        DROP TRIGGER IF EXISTS trg_ledger_entries_balance_check ON ledger_entries;
        DROP TRIGGER IF EXISTS trg_ledger_transactions_balance_check ON ledger_transactions;
        DROP TRIGGER IF EXISTS trg_ledger_entries_no_truncate ON ledger_entries;
        DROP TRIGGER IF EXISTS trg_ledger_transactions_no_truncate ON ledger_transactions;
        DROP TRIGGER IF EXISTS trg_ledger_transactions_immutable ON ledger_transactions;
    """)
    op.execute("DROP FUNCTION IF EXISTS nkchain_assert_transaction_balanced()")
    op.execute("DROP FUNCTION IF EXISTS nkchain_reject_ledger_truncate()")
    op.execute("DROP FUNCTION IF EXISTS nkchain_reject_ledger_transaction_mutation()")
