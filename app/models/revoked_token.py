# NKCHAIN FILE SUMMARY
# Purpose: Server-side revoked JWT identifier model.
# Why this file matters: persists logout state so a bearer token can be rejected before its expiry.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Revoked bearer-token identifiers retained until their expiry."""
from datetime import datetime
from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column
from app.database.connection import Base


# Persists a JWT identifier that has been logged out or otherwise revoked, together with its expiry. The authentication layer checks this table so a signed token can be rejected before its natural expiration.
class RevokedToken(Base):
    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(36), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
