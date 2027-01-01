"""Add persistent IP rate-limit buckets.

Revision ID: 20270101_0006
Revises: 20270101_0005
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
revision = "20270101_0006"
down_revision = "20270101_0005"
branch_labels = None
depends_on = None

def upgrade():
    if "rate_limit_buckets" not in inspect(op.get_bind()).get_table_names():
        op.create_table(
            "rate_limit_buckets",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("action", sa.String(40), nullable=False),
            sa.Column("key_hash", sa.String(64), nullable=False),
            sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
            sa.Column("request_count", sa.Integer(), nullable=False, server_default="0"),
            sa.UniqueConstraint("action", "key_hash", "window_start",
                                name="uq_rate_limit_action_key_window"),
        )
    indexes = {i["name"] for i in inspect(op.get_bind()).get_indexes("rate_limit_buckets")}
    if "ix_rate_limit_buckets_window_start" not in indexes:
        op.create_index("ix_rate_limit_buckets_window_start", "rate_limit_buckets", ["window_start"])

def downgrade():
    # Retain abuse-control history during rollback.
    pass
