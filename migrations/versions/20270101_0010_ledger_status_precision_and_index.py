# NKCHAIN FILE SUMMARY
# Purpose: Complete PostgreSQL ledger status, asset precision and query-index guards.
# Why this file matters: financial posting rules remain authoritative even when Python services are bypassed.

"""Enforce posted status, asset precision and transaction lookup index.

Revision ID: 20270101_0010
Revises: 20270101_0009
"""

from alembic import op
import sqlalchemy as sa

revision = "20270101_0010"
down_revision = "20270101_0009"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()

    invalid_statuses = bind.execute(sa.text("""
        SELECT id, status
        FROM ledger_transactions
        WHERE status IS NULL
           OR status NOT IN ('PENDING', 'COMPLETED', 'FAILED')
        ORDER BY id LIMIT 20
    """)).all()
    if invalid_statuses:
        raise RuntimeError(
            "Cannot add check_transaction_status: invalid historical transaction "
            f"statuses require reconciliation (sample rows: {invalid_statuses})."
        )

    invalid_postings = bind.execute(sa.text("""
        SELECT t.id, t.status
        FROM ledger_transactions AS t
        WHERE (
            t.status = 'COMPLETED'
            AND NOT EXISTS (
                SELECT 1 FROM ledger_entries AS e WHERE e.transaction_id = t.id
            )
        ) OR (
            t.status IN ('PENDING', 'FAILED')
            AND EXISTS (
                SELECT 1 FROM ledger_entries AS e WHERE e.transaction_id = t.id
            )
        ) OR EXISTS (
            SELECT 1
            FROM ledger_entries AS e
            WHERE e.transaction_id = t.id
            GROUP BY e.asset_id
            HAVING SUM(e.debit) <> SUM(e.credit)
        )
        ORDER BY t.id LIMIT 20
    """)).all()
    if invalid_postings:
        raise RuntimeError(
            "Cannot install posted-transaction guards: historical status/entry "
            "combinations or per-asset balances require reconciliation; no ledger "
            f"records were changed (sample rows: {invalid_postings})."
        )

    invalid_precision = bind.execute(sa.text("""
        SELECT e.id, e.asset_id
        FROM ledger_entries AS e
        JOIN assets AS a ON a.id = e.asset_id
        WHERE e.debit <> trunc(e.debit, a.decimal_places)
           OR e.credit <> trunc(e.credit, a.decimal_places)
        ORDER BY e.id LIMIT 20
    """)).all()
    if invalid_precision:
        raise RuntimeError(
            "Cannot install asset precision guards: historical ledger entries "
            "exceed their asset decimal_places and require reconciliation; no "
            f"ledger records were changed (sample rows: {invalid_precision})."
        )

    status_constraint = bind.execute(sa.text("""
        SELECT convalidated, pg_get_constraintdef(oid)
        FROM pg_constraint
        WHERE conrelid = 'ledger_transactions'::regclass
          AND conname = 'check_transaction_status'
    """)).scalar_one_or_none()
    if status_constraint is not None and not status_constraint[0]:
        raise RuntimeError(
            "Cannot continue: check_transaction_status exists but is NOT VALID; "
            "validate and reconcile it before upgrading."
        )
    if status_constraint is not None:
        definition = status_constraint[1].upper()
        if (
            "STATUS" not in definition
            or any(value not in definition for value in ("PENDING", "COMPLETED", "FAILED"))
            or " OR " in definition
        ):
            raise RuntimeError(
                "Cannot continue: existing check_transaction_status does not enforce "
                "exactly the supported PENDING, COMPLETED and FAILED status vocabulary."
            )
    if status_constraint is None:
        op.create_check_constraint(
            "check_transaction_status",
            "ledger_transactions",
            "status IN ('PENDING', 'COMPLETED', 'FAILED')",
        )

    # Legacy schemas may have a nullable status column. The preflight above
    # guarantees there are no NULL values before enforcing the ORM's NOT NULL rule.
    op.alter_column(
        "ledger_transactions", "status",
        existing_type=sa.String(length=20), nullable=False,
    )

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

            SELECT status INTO target_status
            FROM ledger_transactions
            WHERE id = target_transaction_id;

            IF NOT FOUND THEN
                RETURN NULL;
            END IF;

            SELECT COUNT(*) INTO entry_count
            FROM ledger_entries
            WHERE transaction_id = target_transaction_id;

            IF target_status = 'COMPLETED' AND entry_count = 0 THEN
                RAISE EXCEPTION
                    'completed ledger transaction % must contain ledger entries',
                    target_transaction_id;
            END IF;

            IF target_status IN ('PENDING', 'FAILED') AND entry_count > 0 THEN
                RAISE EXCEPTION
                    'pending or failed ledger transaction % cannot contain posted ledger entries',
                    target_transaction_id;
            END IF;

            IF EXISTS (
                SELECT 1 FROM ledger_entries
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

    # Widen the storage type without changing existing values. NUMERIC(38,18)
    # rounds inputs before row triggers can inspect them; unconstrained NUMERIC
    # lets the trigger reject a 19th fractional digit while enforcing the same
    # 20-integer/18-fractional capacity explicitly.
    op.alter_column(
        "ledger_entries", "debit",
        existing_type=sa.Numeric(38, 18), type_=sa.Numeric(), existing_nullable=False,
        postgresql_using="debit::numeric",
    )
    op.alter_column(
        "ledger_entries", "credit",
        existing_type=sa.Numeric(38, 18), type_=sa.Numeric(), existing_nullable=False,
        postgresql_using="credit::numeric",
    )

    op.execute("""
        CREATE OR REPLACE FUNCTION nkchain_enforce_ledger_asset_precision()
        RETURNS trigger AS $$
        DECLARE
            allowed_decimals INTEGER;
        BEGIN
            SELECT decimal_places INTO allowed_decimals
            FROM assets WHERE id = NEW.asset_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'ledger entry references an unknown asset %', NEW.asset_id;
            END IF;
            IF abs(NEW.debit) >= 100000000000000000000
               OR abs(NEW.credit) >= 100000000000000000000 THEN
                RAISE EXCEPTION 'ledger entry amount exceeds NUMERIC(38,18) capacity';
            END IF;
            IF NEW.debit <> trunc(NEW.debit, allowed_decimals)
               OR NEW.credit <> trunc(NEW.credit, allowed_decimals) THEN
                RAISE EXCEPTION
                    'ledger entry amount exceeds asset precision of % decimal places',
                    allowed_decimals;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_ledger_entries_asset_precision
        BEFORE INSERT ON ledger_entries
        FOR EACH ROW
        EXECUTE FUNCTION nkchain_enforce_ledger_asset_precision();
    """)

    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_ledger_entries_transaction_id "
        "ON ledger_entries (transaction_id)"
    )


def downgrade():
    op.alter_column(
        "ledger_entries", "debit",
        existing_type=sa.Numeric(), type_=sa.Numeric(38, 18), existing_nullable=False,
        postgresql_using="debit::numeric(38,18)",
    )
    op.alter_column(
        "ledger_entries", "credit",
        existing_type=sa.Numeric(), type_=sa.Numeric(38, 18), existing_nullable=False,
        postgresql_using="credit::numeric(38,18)",
    )
    # Retain the lookup index on downgrade: it may have existed before this
    # revision (for example, created by an application startup metadata check).
    op.execute(
        "DROP TRIGGER IF EXISTS trg_ledger_entries_asset_precision ON ledger_entries"
    )
    op.execute("DROP FUNCTION IF EXISTS nkchain_enforce_ledger_asset_precision()")
    # Restore the previous status-agnostic balancing function before removing
    # the new status constraint. Downgrade is not a routine production rollback.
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
            SELECT status INTO target_status FROM ledger_transactions
            WHERE id = target_transaction_id;
            IF NOT FOUND THEN RETURN NULL; END IF;
            SELECT COUNT(*) INTO entry_count FROM ledger_entries
            WHERE transaction_id = target_transaction_id;
            IF target_status = 'COMPLETED' AND entry_count = 0 THEN
                RAISE EXCEPTION 'completed ledger transaction % must contain ledger entries',
                    target_transaction_id;
            END IF;
            IF EXISTS (
                SELECT 1 FROM ledger_entries WHERE transaction_id = target_transaction_id
                GROUP BY asset_id HAVING SUM(debit) <> SUM(credit)
            ) THEN
                RAISE EXCEPTION 'ledger transaction % is not balanced independently for every asset',
                    target_transaction_id;
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
    """)
    # Intentionally retain check_transaction_status. It may have existed before
    # this revision on some deployments, and retaining it is safer than removing
    # a financial-data constraint during downgrade.
