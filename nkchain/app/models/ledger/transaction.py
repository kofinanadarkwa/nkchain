
"""
This module defines NKChain's LedgerTransaction model.

A ledger transaction represents a financial event.

It provides the transaction's identity, unique reference,
lifecycle status and creation timestamp.

The actual accounting movements are recorded separately
in LedgerEntry records associated with the transaction.
"""

from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class TransactionStatus(StrEnum):
    """
    Defines the permitted lifecycle statuses of a transaction.
    """

    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class LedgerTransaction(Base):
    """
    Represents a financial event recorded by NKChain.

    Each transaction has a unique reference that helps prevent
    duplicate financial operations.

    The transaction groups its associated ledger entries,
    which record the actual debit and credit movements.
    """

    __tablename__ = "ledger_transactions"

    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'COMPLETED', 'FAILED')",
            name="check_transaction_status",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
    )

    reference: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default=TransactionStatus.PENDING.value,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
