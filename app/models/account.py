# NKCHAIN FILE SUMMARY
# Purpose: USER and SYSTEM account persistence model.
# Why this file matters: database constraints enforce mutually exclusive customer ownership and internal system-code identities.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
This module defines NKChain's Account database model.

An account represents a financial account belonging to a
customer or the system.

Accounts do not store individual asset balances. Instead,
their balances are derived from the debit and credit entries
recorded in the ledger.
"""

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class Account(Base):
    """
    Represents a customer or system accounting account.

    USER accounts belong to a customer.
    SYSTEM accounts belong to NKChain and are identified
    by a unique code.

    An account can hold multiple assets because individual
    ledger entries identify the asset involved.
    """

    __tablename__ = "accounts"

    __table_args__ = (
        CheckConstraint(
            "account_type IN ('USER', 'SYSTEM')",
            name="check_account_type",
        ),
        CheckConstraint(
            "(account_type = 'USER' AND user_id IS NOT NULL AND code IS NULL) "
            "OR "
            "(account_type = 'SYSTEM' AND user_id IS NULL AND code IS NOT NULL)",
            name="check_account_ownership",
        ),
        UniqueConstraint(
            "code",
            name="uq_accounts_code",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
    )

    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"),
        nullable=True,
    )

    account_type: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default="USER",
    )

    # Identifies the purpose of a system account.
    # Examples: EXTERNAL_FUNDING, FEE_REVENUE.
    # Customer accounts have no code.
    code: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
