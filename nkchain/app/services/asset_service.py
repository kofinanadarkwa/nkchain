
"""
This module manages NKChain's Asset Registry.

It handles asset registration, lookup and validation so that
supported assets and their metadata are managed through the database
rather than hardcoded into individual services.
"""

from decimal import Decimal

from sqlalchemy import select
#from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.asset import Asset


def register_asset(
    db: Session,
    symbol: str,
    name: str,
    decimal_places: int,
) -> Asset:
    """
    Registers a new asset in NKChain.

    Asset symbols are normalized to uppercase to ensure consistent
    identification and prevent duplicate symbols with different casing.

    The caller owns the transaction boundary and must commit or roll
    back the session.
    """

    if not symbol or not symbol.strip():
        raise ValueError("Asset symbol cannot be empty.")

    if not name or not name.strip():
        raise ValueError("Asset name cannot be empty.")

    if not isinstance(decimal_places, int) or isinstance(decimal_places, bool):
        raise ValueError("Decimal places must be an integer.")

    if not 0 <= decimal_places <= 18:
        raise ValueError("Decimal places must be between 0 and 18.")

    symbol = symbol.strip().upper()
    name = name.strip()

    asset = Asset(
        symbol=symbol,
        name=name,
        decimal_places=decimal_places,
        is_active=True,
    )

    db.add(asset)
    db.flush()

    return asset


def get_asset_by_symbol(
    db: Session,
    symbol: str,
) -> Asset:
    """
    Retrieves an asset using its canonical symbol.

    Raises:
        ValueError: If the symbol is empty or the asset does not exist.
    """

    if not symbol or not symbol.strip():
        raise ValueError("Asset symbol cannot be empty.")

    normalized_symbol = symbol.strip().upper()

    asset = db.scalar(
        select(Asset).where(Asset.symbol == normalized_symbol)
    )

    if asset is None:
        raise ValueError(f"Asset '{normalized_symbol}' is not registered.")

    return asset


def get_active_asset(
    db: Session,
    symbol: str,
) -> Asset:
    """
    Retrieves an asset that is registered and currently active.

    Inactive assets remain available for historical ledger queries,
    but cannot be used for new transactions.
    """

    asset = get_asset_by_symbol(db, symbol)

    if not asset.is_active:
        raise ValueError(f"Asset '{asset.symbol}' is inactive.")

    return asset


def validate_asset_amount(
    asset: Asset,
    amount: Decimal,
) -> None:
    """
    Validates an amount against the asset's permitted decimal precision.

    Decimal arithmetic is used to avoid floating-point inaccuracies.
    """

    if not isinstance(amount, Decimal):
        raise ValueError("Asset amounts must use Decimal.")

    if not amount.is_finite():
        raise ValueError("Asset amount must be finite.")

    if amount <= 0:
        raise ValueError("Asset amount must be greater than zero.")

    fractional_digits = max(
        0,
        -amount.as_tuple().exponent,
    )

    if fractional_digits > asset.decimal_places:
        raise ValueError(
            f"{asset.symbol} supports a maximum of "
            f"{asset.decimal_places} decimal places."
        )
