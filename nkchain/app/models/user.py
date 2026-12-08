
"""
This module defines NKChain's User database model.

A User represents a customer who can own one or more
financial accounts within NKChain.

Customer identity is kept separate from financial accounting.
Account balances and transaction history are maintained
through the ledger, not through the User model.
"""

from datetime import datetime, timezone

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class User(Base):
    """
    Represents a customer registered with NKChain.

    Each user has a unique username and creation timestamp.

    Financial operations are associated with the user's
    accounts rather than directly with the User record.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(
        primary_key=True,
    )

    username: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
