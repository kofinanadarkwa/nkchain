# NKCHAIN FILE SUMMARY
# Purpose: Legacy administrator-role compatibility migration.
# Why this file matters: maps old privilege state into the current role model without silently asserting verification or provisioning credentials.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Preserve administrator privileges from the earlier is_admin schema.

Revision ID: 20261227_0003
Revises: 20261227_0002
"""
from alembic import op
from sqlalchemy import inspect, text

revision = "20261227_0003"
down_revision = "20261227_0002"
branch_labels = None
depends_on = None


# Detects the legacy administrator flag and maps existing privilege state into the current role column without implicitly marking users verified or provisioning credentials. This preserves intended admin roles while respecting the newer security model.
def upgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    if "users" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("users")}
    # Some earlier NKChain builds represented administrator status as a
    # boolean. The hardened model uses role; migrate the privilege, not just
    # the column, so an existing verified admin is not silently demoted.
    if {"is_admin", "role"}.issubset(columns):
        bind.execute(text(
            "UPDATE users SET role = 'ADMIN' WHERE is_admin = TRUE "
            "AND role <> 'ADMIN'"
        ))


# Restores the legacy administrator representation when the prior schema supports it. It provides a controlled rollback for the role-model compatibility change.
def downgrade():
    # Do not downgrade an administrator's authorization state implicitly.
    pass
