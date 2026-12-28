"""Add per-user token version for immediate session invalidation.

Revision ID: 20261228_0004
Revises: 20261227_0003
"""
from alembic import op
import sqlalchemy as sa

revision = "20261228_0004"
down_revision = "20261227_0003"
branch_labels = None
depends_on = None


def upgrade():
    # Existing users start at version zero; legacy tokens without the claim
    # remain valid until their normal expiry unless the account is reset.
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade():
    op.drop_column("users", "token_version")
