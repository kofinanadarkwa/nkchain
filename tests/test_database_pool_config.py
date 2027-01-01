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
        "DB_STATEMENT_TIMEOUT_MS": "4500",
        "DB_LOCK_TIMEOUT_MS": "1200",
    }) == {
        "pool_size": 4,
        "max_overflow": 2,
        "pool_timeout": 25,
        "pool_recycle": 900,
        "statement_timeout_ms": 4500,
        "lock_timeout_ms": 1200,
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("DB_POOL_SIZE", "not-a-number"),
        ("DB_MAX_OVERFLOW", "1.5"),
        ("DB_POOL_TIMEOUT", "fast"),
        ("DB_POOL_RECYCLE_SECONDS", "never"),
        ("DB_STATEMENT_TIMEOUT_MS", "slow"),
        ("DB_LOCK_TIMEOUT_MS", "forever"),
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
        ("DB_STATEMENT_TIMEOUT_MS", "0"),
        ("DB_LOCK_TIMEOUT_MS", "-1"),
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



def test_application_engine_passes_postgres_timeout_options(monkeypatch):
    import app.database.pool_config as pool_config

    captured = {}

    def fake_create_engine(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(pool_config, "create_engine", fake_create_engine)
    pool_config.create_application_engine(
        "postgresql://user:password@localhost/nkchain",
        {
            "DB_STATEMENT_TIMEOUT_MS": "4500",
            "DB_LOCK_TIMEOUT_MS": "1200",
        },
    )

    assert captured["connect_args"]["options"] == (
        "-c statement_timeout=4500 -c lock_timeout=1200"
    )


def test_application_engine_rejects_non_postgresql_database_url():
    from app.database.pool_config import create_application_engine

    with pytest.raises(ValueError, match="must use PostgreSQL"):
        create_application_engine("sqlite:///not-supported.db", {})
