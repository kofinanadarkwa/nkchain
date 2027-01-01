"""Persist escalating username and source-IP authentication throttles.

Revision ID: 20270101_0007
Revises: 20270101_0006
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20270101_0007"
down_revision = "20270101_0006"
branch_labels = None
depends_on = None


def upgrade():
    if "auth_attempts" not in inspect(op.get_bind()).get_table_names():
        op.create_table(
            "auth_attempts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("action", sa.String(32), nullable=False),
            sa.Column("key_hash", sa.String(64), nullable=False),
            sa.Column("failure_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("key_hash", name="uq_auth_attempts_key_hash"),
        )


def downgrade():
    op.drop_table("auth_attempts")
