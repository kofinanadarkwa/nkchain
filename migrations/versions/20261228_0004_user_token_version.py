# NKCHAIN FILE SUMMARY
# Purpose: Per-user session invalidation schema migration.
# Why this file matters: a version counter invalidates previously issued sessions after credential changes without storing every issued token.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Add per-user token version for immediate session invalidation.

Revision ID: 20261228_0004
Revises: 20261227_0003
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261228_0004"
down_revision = "20261227_0003"
branch_labels = None
depends_on = None


# Adds token_version to existing user tables when it is missing, while remaining safe on fresh schemas where current metadata may already include it. This enables immediate invalidation of previously issued JWT sessions.
def upgrade():
    # Revision 0001 uses current model metadata to create missing tables on a
    # fresh install. In that path token_version already exists; older existing
    # installations may still need the column added here.
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("users")}
    if "token_version" not in columns:
        op.add_column(
            "users",
            sa.Column("token_version", sa.Integer(), server_default="0", nullable=False),
        )


# Removes token_version when rolling back this revision. This is a schema rollback only and should be coordinated with the application version that reads the field.
def downgrade():
    # Removing this field would disable account-wide session invalidation.
    # Keep it during downgrade rather than silently weakening authentication.
    pass
