# NKCHAIN FILE SUMMARY
# Purpose: Audit-log and revoked-token schema migration.
# Why this file matters: separates privileged event history and token revocation from the financial ledger, retaining security data on downgrade.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Add administrative audit records and server-side token revocation.

Revision ID: 20261227_0002
Revises: 20261227_0001
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261227_0002"
down_revision = "20261227_0001"
branch_labels = None
depends_on = None


# Creates the audit-log and revoked-token structures when absent, using schema introspection to support both fresh and upgraded installations. These tables separate operational accountability and session revocation from financial postings.
def upgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    # Revision 0001 owns only the five foundational tables. This revision
    # creates audit and session tables on both fresh and legacy installations.
    if "audit_logs" not in tables:
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("action", sa.String(80), nullable=False),
            sa.Column("target_type", sa.String(40), nullable=False),
            sa.Column("target_id", sa.String(100), nullable=False),
            sa.Column("details", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
    if "revoked_tokens" not in tables:
        op.create_table(
            "revoked_tokens",
            sa.Column("jti", sa.String(36), primary_key=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        )

    inspector = inspect(bind)
    audit_indexes = {item["name"] for item in inspector.get_indexes("audit_logs")}
    if "ix_audit_logs_actor_user_id" not in audit_indexes:
        op.create_index("ix_audit_logs_actor_user_id", "audit_logs", ["actor_user_id"])
    revoked_indexes = {item["name"] for item in inspector.get_indexes("revoked_tokens")}
    if "ix_revoked_tokens_expires_at" not in revoked_indexes:
        op.create_index("ix_revoked_tokens_expires_at", "revoked_tokens", ["expires_at"])


# Removes or reverts the structures introduced by this revision where safe. The downgrade path must not erase unrelated ledger or customer records.
def downgrade():
    # Retain security and audit history during downgrade. Removing it could
    # erase evidence or make previously revoked tokens usable again.
    pass
