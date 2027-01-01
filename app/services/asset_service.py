# NKCHAIN FILE SUMMARY
# Purpose: Asset Registry business rules and amount validation.
# Why this file matters: one normalization/precision policy is shared by posting paths; inactive assets remain resolvable for historical queries.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""
Business rules for NKChain's database-backed Asset Registry.

Inactive assets remain queryable for historical accounting, while new
postings must resolve an active asset. Registry changes are explicit
operations because changing asset metadata affects future validation.
"""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.asset import Asset


# Validates and normalizes asset metadata, creates an active registry record and flushes without committing. Centralizing symbol and precision rules ensures every posting path uses the same asset definition.
def register_asset(db: Session, symbol: str, name: str, decimal_places: int) -> Asset:
    if not symbol or not symbol.strip():
        raise ValueError("Asset symbol cannot be empty.")
    if not name or not name.strip():
        raise ValueError("Asset name cannot be empty.")
    if not isinstance(decimal_places, int) or isinstance(decimal_places, bool):
        raise ValueError("Decimal places must be an integer.")
    if not 0 <= decimal_places <= 18:
        raise ValueError("Decimal places must be between 0 and 18.")

    normalized_symbol = symbol.strip().upper()
    if len(normalized_symbol) > 20:
        raise ValueError("Asset symbol cannot exceed 20 characters.")

    asset = Asset(
        symbol=normalized_symbol,
        name=name.strip(),
        decimal_places=decimal_places,
        is_active=True,
    )
    db.add(asset)
    db.flush()
    return asset


# Normalizes a symbol and resolves it even when inactive. Historical ledger inspection needs to keep recognizing an asset after administrators disable it.
def get_asset_by_symbol(db: Session, symbol: str) -> Asset:
    if not symbol or not symbol.strip():
        raise ValueError("Asset symbol cannot be empty.")
    normalized_symbol = symbol.strip().upper()
    asset = db.scalar(select(Asset).where(Asset.symbol == normalized_symbol))
    if asset is None:
        raise ValueError(f"Asset '{normalized_symbol}' is not registered.")
    return asset


# Resolves an asset and rejects it when inactive. New financial postings use this method so disabled assets cannot be used for new transfers.
def get_active_asset(db: Session, symbol: str) -> Asset:
    # Hold a row lock until the posting transaction commits. Asset deactivation
    # takes a conflicting lock, so the two operations serialize safely.
    asset = db.scalar(
        select(Asset).where(Asset.symbol == symbol.strip().upper()).with_for_update()
    )
    if asset is None:
        raise ValueError(f"Asset '{symbol.strip().upper()}' is not registered.")
    if not asset.is_active:
        raise ValueError(f"Asset '{asset.symbol}' is inactive.")
    return asset


# Changes an asset's activation flag and flushes the update without committing. The API can combine the state change with its audit event in one transaction.
def set_asset_active(db: Session, symbol: str, is_active: bool) -> Asset:
    # Serialize registry changes with posting paths that hold a row lock while
    # validating active state and writing their ledger entries.
    normalized_symbol = symbol.strip().upper()
    asset = db.scalar(
        select(Asset).where(Asset.symbol == normalized_symbol).with_for_update()
    )
    if asset is None:
        raise ValueError(f"Asset '{normalized_symbol}' is not registered.")
    asset.is_active = is_active
    db.flush()
    return asset


# Returns all registered assets in symbol order. Stable ordering makes asset discovery predictable for API and CLI clients.
def list_assets(db: Session) -> list[Asset]:
    return list(db.scalars(select(Asset).order_by(Asset.symbol)).all())


# Checks that an amount is a finite, positive Decimal within both the database numeric capacity and the asset's configured fractional precision. This prevents binary-float errors, silent rounding and unsupported precision from entering the ledger.
def validate_asset_amount(asset: Asset, amount: Decimal) -> None:
    if not isinstance(amount, Decimal):
        raise ValueError("Asset amounts must use Decimal.")
    if not amount.is_finite():
        raise ValueError("Asset amount must be finite.")
    if amount <= 0:
        raise ValueError("Asset amount must be greater than zero.")

    # Numeric(38,18) allows at most 20 integer digits; reject overflow
    # before PostgreSQL rounds or rejects a value at persistence time.
    integer_digits = max(0, amount.adjusted() + 1)
    if integer_digits > 20:
        raise ValueError("Asset amount exceeds the ledger's maximum precision.")

    fractional_digits = max(0, -amount.as_tuple().exponent)
    if fractional_digits > asset.decimal_places:
        raise ValueError(
            f"{asset.symbol} supports a maximum of "
            f"{asset.decimal_places} decimal places."
        )
