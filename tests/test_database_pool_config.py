"""Tests for validated SQLAlchemy application pool configuration."""

import pytest

from app.database.pool_config import get_database_pool_settings


def test_pool_settings_have_documented_defaults():
    assert get_database_pool_settings({}) == {
        "pool_size": 10,
        "max_overflow": 10,
        "pool_timeout": 10,
        "pool_recycle": 1800,
        "statement_timeout_ms": 8000,
        "lock_timeout_ms": 3000,
    }


def test_pool_settings_read_all_environment_overrides():
    assert get_database_pool_settings({
        "DB_POOL_SIZE": "4",
        "DB_MAX_OVERFLOW": "2",
        "DB_POOL_TIMEOUT": "25",
        "DB_POOL_RECYCLE_SECONDS": "900",
    }) == {
        "pool_size": 4,
        "max_overflow": 2,
        "pool_timeout": 25,
        "pool_recycle": 900,
        "statement_timeout_ms": 8000,
        "lock_timeout_ms": 3000,
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("DB_POOL_SIZE", "not-a-number"),
        ("DB_MAX_OVERFLOW", "1.5"),
        ("DB_POOL_TIMEOUT", "fast"),
        ("DB_POOL_RECYCLE_SECONDS", "never"),
    ],
)
def test_pool_settings_reject_non_integer_values(key, value):
    with pytest.raises(ValueError, match=key):
        get_database_pool_settings({key: value})


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("DB_POOL_SIZE", "0"),
        ("DB_POOL_SIZE", "-1"),
        ("DB_MAX_OVERFLOW", "-1"),
        ("DB_POOL_TIMEOUT", "0"),
        ("DB_POOL_TIMEOUT", "-5"),
        ("DB_POOL_RECYCLE_SECONDS", "0"),
        ("DB_POOL_RECYCLE_SECONDS", "-2"),
    ],
)
def test_pool_settings_reject_out_of_range_values(key, value):
    with pytest.raises(ValueError, match=key):
        get_database_pool_settings({key: value})


def test_pool_recycle_minus_one_disables_connection_recycling():
    assert get_database_pool_settings({"DB_POOL_RECYCLE_SECONDS": "-1"})[
        "pool_recycle"
    ] == -1



def test_application_engine_receives_validated_pool_settings():
    from app.database.pool_config import create_application_engine

    engine = create_application_engine(
        "postgresql+psycopg2://user:password@localhost/nkchain",
        {
            "DB_POOL_SIZE": "3",
            "DB_MAX_OVERFLOW": "1",
            "DB_POOL_TIMEOUT": "7",
            "DB_POOL_RECYCLE_SECONDS": "600",
        },
    )
    try:
        assert engine.pool.size() == 3
        assert engine.pool._max_overflow == 1
        assert engine.pool._timeout == 7
        assert engine.pool._recycle == 600
    finally:
        engine.dispose()
