# NKCHAIN FILE SUMMARY
# Purpose: Registered asset metadata persistence model.
# Why this file matters: a database-backed registry avoids hardcoded asset lists and retains precision and activation metadata for historical records.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
This module defines the Asset model.

The Asset Registry stores supported asset metadata in the database.
This allows NKChain to register new assets without hardcoding each
asset into the ledger and transfer services.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class Asset(Base):
    """
    Represents an asset supported by NKChain.

    Asset metadata is stored centrally so that the application can
    validate assets and their permitted decimal precision dynamically.
    """

    __tablename__ = "assets"

    __table_args__ = (
        CheckConstraint(
            "decimal_places >= 0 AND decimal_places <= 18",
            name="check_asset_decimal_places",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
    )

    symbol: Mapped[str] = mapped_column(#The canonical identifier, such as USDT or USDC.
        String(20),
        unique=True,
        nullable=False,
        #index=True, (commented to avoid potentiallly redundant indexing)
    )

    name: Mapped[str] = mapped_column(#A descriptive name, such as Tether USD.
        String(100),
        nullable=False,
    )

    decimal_places: Mapped[int] = mapped_column(#Determines the maximum fractional precision allowed for that asset.
        Integer,
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(#Allows you to disable an asset without deleting its historical records.
        Boolean,
        default=True,
        nullable=False,
    )
