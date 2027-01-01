# NKCHAIN FILE SUMMARY
# Purpose: Individual debit/credit ledger posting model.
# Why this file matters: postings are the balance source of truth; row constraints and append-only protection preserve accounting evidence.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
This module defines individual debit and credit entries in NKChain's ledger.

Each entry belongs to an account, a ledger transaction and a registered
asset. Account balances are derived by aggregating these entries.

Database constraints ensure that each entry contains exactly one
positive debit or credit amount. Transaction-level balancing is
validated by the ledger service before the transaction is committed.
"""

from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class LedgerEntry(Base):
    """
    Represents an individual debit or credit entry in NKChain's ledger.

    Each entry records the effect of a financial event on an account
    for a particular registered asset.

    The database enforces that each entry contains exactly one
    positive debit or credit amount.

    Account balances are derived by aggregating these entries.
    """

    __tablename__ = "ledger_entries"

    __table_args__ = (
        CheckConstraint(
            "debit >= 0 AND credit >= 0",
            name="check_ledger_amounts_nonnegative",
        ),

        CheckConstraint(
            "(debit > 0 AND credit = 0) "
            "OR (credit > 0 AND debit = 0)",
            name="check_ledger_entry_one_side",
        ),

        Index(
            "ix_ledger_entries_transaction_id",
            "transaction_id",
        ),
        Index(
            "ix_ledger_entries_account_asset",
            "account_id",
            "asset_id",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
    )

    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("ledger_transactions.id"),
        nullable=False,
    )

    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id"),
        nullable=False,
    )

    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id"),
        nullable=False,
    )

    # The migration widens the physical column to unconstrained NUMERIC so a
    # BEFORE INSERT trigger can reject precision beyond the asset scale before
    # PostgreSQL typmod coercion. The trigger preserves the former 38,18 range.
    debit: Mapped[Decimal] = mapped_column(
        Numeric(),
        default=Decimal("0"),
        nullable=False,
    )

    credit: Mapped[Decimal] = mapped_column(
        Numeric(38, 18),
        default=Decimal("0"),
        nullable=False,
    )
