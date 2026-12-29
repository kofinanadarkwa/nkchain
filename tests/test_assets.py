# NKCHAIN FILE SUMMARY
# Purpose: Asset Registry behavior tests.
# Why this file matters: protects symbol normalization, precision, activation and historical lookup rules.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
Tests for NKChain's Asset Registry.

These tests verify asset registration, symbol normalization,
asset lookup and asset-specific decimal precision validation.
"""

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.services.asset_service import (
    register_asset,
    get_asset_by_symbol,
    get_active_asset,
    validate_asset_amount,
)


# Verifies a valid asset can be registered with its metadata and default active state.
def test_register_asset(db):
    asset = register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=6,
    )

    db.commit()

    assert asset.id is not None
    assert asset.symbol == "USDT"
    assert asset.name == "Tether USD"
    assert asset.decimal_places == 6
    assert asset.is_active is True


# Verifies asset symbols are normalized to uppercase before persistence to prevent case-based duplicates.
def test_register_asset_normalizes_symbol(db):
    asset = register_asset(
        db=db,
        symbol="usdt",
        name="Tether USD",
        decimal_places=6,
    )

    assert asset.symbol == "USDT"


# Verifies a registered asset can be retrieved by its normalized symbol.
def test_get_asset_by_symbol(db):
    register_asset(
        db=db,
        symbol="USDC",
        name="USD Coin",
        decimal_places=6,
    )

    db.flush()

    asset = get_asset_by_symbol(db, "usdc")

    assert asset.symbol == "USDC"


# Verifies active assets can be resolved for new financial postings.
def test_get_active_asset(db):
    register_asset(
        db=db,
        symbol="ETH",
        name="Ethereum",
        decimal_places=18,
    )

    db.flush()

    asset = get_active_asset(db, "eth")

    assert asset.symbol == "ETH"
    assert asset.is_active is True


# Verifies an unknown symbol raises a domain error rather than silently creating an asset.
def test_get_asset_by_symbol_rejects_unknown_asset(db):
    with pytest.raises(ValueError, match="not registered"):
        get_asset_by_symbol(db, "UNKNOWN")


# Verifies deactivated assets cannot be used for new postings.
def test_get_active_asset_rejects_inactive_asset(db):
    asset = register_asset(
        db=db,
        symbol="BTC",
        name="Bitcoin",
        decimal_places=8,
    )

    asset.is_active = False
    db.flush()

    with pytest.raises(ValueError, match="inactive"):
        get_active_asset(db, "BTC")


# Verifies amounts within an asset's configured decimal precision are accepted.
def test_validate_asset_amount_accepts_valid_precision(db):
    asset = register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=6,
    )

    validate_asset_amount(asset, Decimal("100.123456"))


# Verifies amounts with too many fractional digits are rejected before ledger persistence.
def test_validate_asset_amount_rejects_excess_precision(db):
    asset = register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=6,
    )

    with pytest.raises(ValueError, match="maximum"):
        validate_asset_amount(asset, Decimal("100.1234567"))


# Verifies zero and negative amounts cannot be used as financial transfer quantities.
def test_validate_asset_amount_rejects_non_positive_amount(db):
    asset = register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=6,
    )

    with pytest.raises(ValueError, match="greater than zero"):
        validate_asset_amount(asset, Decimal("0"))


# Verifies NaN and infinite values are rejected as invalid monetary amounts.
def test_validate_asset_amount_rejects_non_finite_amount(db):
    asset = register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=6,
    )

    with pytest.raises(ValueError, match="finite"):
        validate_asset_amount(asset, Decimal("NaN"))


# Verifies blank asset symbols cannot enter the registry.
def test_register_asset_rejects_empty_symbol(db):
    with pytest.raises(ValueError, match="symbol cannot be empty"):
        register_asset(
            db=db,
            symbol="   ",
            name="Tether USD",
            decimal_places=6,
        )


# Verifies blank asset names cannot enter the registry.
def test_register_asset_rejects_empty_name(db):
    with pytest.raises(ValueError, match="name cannot be empty"):
        register_asset(
            db=db,
            symbol="USDT",
            name="   ",
            decimal_places=6,
        )


@pytest.mark.parametrize("decimal_places", [-1, 19, 2.5, True])
# Verifies unsupported precision values are rejected by the asset registry.
def test_register_asset_rejects_invalid_decimal_places(db, decimal_places):
    with pytest.raises(ValueError):
        register_asset(
            db=db,
            symbol="USDT",
            name="Tether USD",
            decimal_places=decimal_places,
        )


# Verifies the registry cannot contain duplicate normalized asset symbols.
def test_register_asset_rejects_duplicate_symbol(db):
    register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=6,
    )

    with pytest.raises(IntegrityError):
        register_asset(
            db=db,
            symbol="usdt",
            name="Another Tether USD",
            decimal_places=6,
        )

    db.rollback()



# Verifies monetary values must be Decimal rather than binary floating-point or another numeric type.
def test_validate_asset_amount_rejects_non_decimal(db):
    asset = register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=6,
    )

    with pytest.raises(ValueError, match="must use Decimal"):
        validate_asset_amount(asset, 100.25)


# Verifies negative monetary values are rejected independently of schema validation.
def test_validate_asset_amount_rejects_negative_amount(db):
    asset = register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=6,
    )

    with pytest.raises(ValueError, match="greater than zero"):
        validate_asset_amount(asset, Decimal("-10"))


# Verifies fractional scale is checked consistently, including values whose extra digits are trailing zeros.
def test_validate_asset_amount_rejects_excess_trailing_zero_precision(db):
    asset = register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=2,
    )

    with pytest.raises(ValueError, match="maximum"):
        validate_asset_amount(asset, Decimal("10.250"))


# Verifies inactive assets remain resolvable for historical transaction and balance inspection.
def test_get_asset_by_symbol_returns_inactive_asset(db):
    asset = register_asset(
        db=db,
        symbol="BTC",
        name="Bitcoin",
        decimal_places=8,
    )

    asset.is_active = False
    db.flush()

    retrieved_asset = get_asset_by_symbol(db, "BTC")

    assert retrieved_asset.id == asset.id
    assert retrieved_asset.is_active is False


# Verifies amounts exceeding the database numeric integer capacity are rejected before PostgreSQL coercion.
def test_validate_asset_amount_rejects_numeric_integer_overflow(db):
    asset = register_asset(
        db=db,
        symbol="USDT",
        name="Tether USD",
        decimal_places=18,
    )

    with pytest.raises(ValueError, match="maximum precision"):
        validate_asset_amount(asset, Decimal("1" + "0" * 20))
