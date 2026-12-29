# NKCHAIN FILE SUMMARY
# Purpose: User identity and authorization-state model.
# Why this file matters: credentials, role, verification and token version belong to identity state rather than account balances or ledger records.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Customer identity and authorization attributes, separate from ledger balances."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


# Represents a customer's or administrator's identity and current authorization state. Password hashes, role, verification and token version are kept here so authentication decisions use current database state rather than trusting stale token claims.
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    # Store only a slow password hash; plaintext credentials must never enter the DB.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Existing accounts default to unverified customer status after migration.
    role: Mapped[str] = mapped_column(String(20), default="CUSTOMER", nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Incrementing this value invalidates every previously issued access token.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
