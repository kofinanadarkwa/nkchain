"""Support operator-scoped throttle cleanup and bootstrap audit attribution.

Revision ID: 20270101_0008
Revises: 20270101_0007
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20270101_0008"
down_revision = "20270101_0007"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    if "auth_attempts" in tables:
        columns = {column["name"] for column in inspector.get_columns("auth_attempts")}
        if "username_hash" not in columns:
            # Existing buckets are short-lived security state. Their username
            # cannot be recovered from the old composite HMAC, so discard them
            # once during migration rather than leave un-clearable stale rows.
            op.execute(sa.text("DELETE FROM auth_attempts"))
            op.add_column(
                "auth_attempts",
                sa.Column("username_hash", sa.String(64), nullable=False),
            )
        indexes = {item["name"] for item in inspect(bind).get_indexes("auth_attempts")}
        if "ix_auth_attempts_username_hash" not in indexes:
            op.create_index(
                "ix_auth_attempts_username_hash",
                "auth_attempts",
                ["username_hash"],
            )

    if "audit_logs" in tables:
        columns = {column["name"]: column for column in inspect(bind).get_columns("audit_logs")}
        if "actor_source" not in columns:
            op.add_column("audit_logs", sa.Column("actor_source", sa.String(80), nullable=True))
        if columns.get("actor_user_id", {}).get("nullable") is False:
            op.alter_column(
                "audit_logs",
                "actor_user_id",
                existing_type=sa.Integer(),
                nullable=True,
            )


def downgrade():
    # Preserve audit history and throttle state. The actor column remains
    # nullable so trusted bootstrap events are not deleted or misattributed.
    pass
