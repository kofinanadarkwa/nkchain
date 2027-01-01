# NKCHAIN FILE SUMMARY
# Purpose: Administrative audit-event persistence model.
# Why this file matters: privileged state changes need attributable history separate from financial ledger postings.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Audit trail for privileged operations; financial postings remain in the ledger.

Audit records explain administrative state changes without modifying the
append-only accounting history.
"""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, mapped_column
from app.database.connection import Base


# Stores an attributable record of a privileged operational change, including actor, target, details and timestamp. It complements rather than replaces the financial ledger: audit events explain administrative actions, while ledger entries record monetary movements.
class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Null for trusted deployment-operator actions performed before an admin
    # exists; actor_source identifies that non-user execution context.
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    actor_source: Mapped[str | None] = mapped_column(String(80), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
