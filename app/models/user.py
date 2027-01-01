# NKCHAIN FILE SUMMARY
# Purpose: User identity, credential and authentication-throttle state.
# Why this file matters: authentication controls are kept separate from ledger accounts; lockout affects login only and never disables financial account receipt.
"""Customer identity and authentication state."""
from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from app.database.connection import Base

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Recovery phrases are slow-hashed. Plaintext is never persisted or exposed to administrators.
    reset_phrase_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(20), default="CUSTOMER", nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Retained for compatibility with historical schemas and trusted operator
    # cleanup scripts. Current authentication decisions use AuthAttempt's
    # username/action/source-IP buckets, not these account-wide counters.
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recovery_phrase_failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    recovery_phrase_locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
