"""Add hashed recovery credentials, login lockout and approval-based reset requests.

Revision ID: 20270101_0005
Revises: 20261228_0004
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
revision = "20270101_0005"
down_revision = "20261228_0004"
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    columns = {c["name"] for c in inspect(bind).get_columns("users")}
    additions = [
        sa.Column("reset_phrase_hash", sa.String(255), nullable=True),
        sa.Column("failed_login_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recovery_phrase_failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("recovery_phrase_locked_until", sa.DateTime(timezone=True), nullable=True),
    ]
    for column in additions:
        if column.name not in columns:
            op.add_column("users", column)
    tables = set(inspect(bind).get_table_names())
    if "password_reset_requests" not in tables:
        op.create_table(
            "password_reset_requests",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("receipt_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("decided_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("reset_token_hash", sa.String(64), nullable=True, unique=True),
            sa.Column("reset_token_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("reset_token_delivered_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        )
    indexes = {i["name"] for i in inspect(bind).get_indexes("password_reset_requests")}
    for name, cols in [
        ("ix_password_reset_requests_user_id", ["user_id"]),
        ("ix_password_reset_requests_status", ["status"]),
        ("ix_password_reset_requests_created_at", ["created_at"]),
    ]:
        if name not in indexes:
            op.create_index(name, "password_reset_requests", cols)

def downgrade():
    # Retain recovery and authentication history on downgrade; dropping these
    # columns/tables could weaken security or destroy pending recovery evidence.
    pass
