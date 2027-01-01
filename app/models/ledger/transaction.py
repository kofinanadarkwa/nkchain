# NKCHAIN FILE SUMMARY
# Purpose: Financial transaction header and immutable final status classification.
# Why this file matters: a unique reference, request fingerprint and reversal link provide durable operation identity, retry safety and correction lineage.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""
This module defines NKChain's LedgerTransaction model.

A ledger transaction represents one financial event. Its status is an
immutable final classification: COMPLETED means posted, while PENDING and
FAILED are unposted records. Its entries hold the accounting movements; the
transaction groups them under a stable reference for retries and audits.
"""

from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


# Defines the allowed final status classifications for a ledger transaction. Restricting the vocabulary keeps posting state consistent across services, APIs and database constraints.
class TransactionStatus(StrEnum):
    """Final classification of a financial event, not a mutable lifecycle."""

    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


# Groups the debit and credit postings for one financial event under a unique reference. Its request fingerprint supports safe retries, while its reversal link preserves correction lineage without rewriting the original transaction.
class LedgerTransaction(Base):
    __tablename__ = "ledger_transactions"

    __table_args__ = (
        UniqueConstraint("reversal_of_id", name="uq_ledger_transactions_reversal_of"),
        CheckConstraint(
            "status IN ('PENDING', 'COMPLETED', 'FAILED')",
            name="check_transaction_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    reference: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )

    # A retry must match the original request, not merely reuse its key.
    # Nullable preserves compatibility with historical transactions.
    request_hash: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    # A compensating transaction points to its original posting; the unique
    # constraint prevents two independent reversals of the same event.
    reversal_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("ledger_transactions.id"),
        nullable=True,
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
