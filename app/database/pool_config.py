# NKCHAIN FILE SUMMARY
# Purpose: Parse and validate SQLAlchemy connection-pool environment settings.
# Why this file matters: invalid or ignored pool settings can cause connection exhaustion or unexpected latency under load.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Validated environment configuration for the application SQLAlchemy pool."""

from collections.abc import Mapping
import os

from sqlalchemy import create_engine


_DEFAULTS = {
    "DB_POOL_SIZE": 10,
    "DB_MAX_OVERFLOW": 10,
    "DB_POOL_TIMEOUT": 10,
    "DB_POOL_RECYCLE_SECONDS": 1800,
    "DB_STATEMENT_TIMEOUT_MS": 8000,
    "DB_LOCK_TIMEOUT_MS": 3000,
}


def _read_integer(environ: Mapping[str, str], name: str, default: int) -> int:
    raw_value = environ.get(name)
    if raw_value is None:
        return default
    try:
        return int(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer") from exc


def get_database_pool_settings(
    environ: Mapping[str, str] | None = None,
) -> dict[str, int]:
    """Return validated SQLAlchemy pool and PostgreSQL timeout settings.

    A recycle value of -1 explicitly disables age-based connection recycling,
    matching SQLAlchemy's documented pool_recycle behavior.
    """
    source = os.environ if environ is None else environ
    values = {
        name: _read_integer(source, name, default)
        for name, default in _DEFAULTS.items()
    }

    if values["DB_POOL_SIZE"] < 1:
        raise ValueError("DB_POOL_SIZE must be at least 1")
    if values["DB_MAX_OVERFLOW"] < 0:
        raise ValueError("DB_MAX_OVERFLOW must be zero or greater")
    if values["DB_POOL_TIMEOUT"] < 1:
        raise ValueError("DB_POOL_TIMEOUT must be at least 1 second")
    if values["DB_POOL_RECYCLE_SECONDS"] != -1 and values[
        "DB_POOL_RECYCLE_SECONDS"
    ] < 1:
        raise ValueError(
            "DB_POOL_RECYCLE_SECONDS must be -1 (disabled) or at least 1 second"
        )
    for name in ("DB_STATEMENT_TIMEOUT_MS", "DB_LOCK_TIMEOUT_MS"):
        if values[name] < 1:
            raise ValueError(f"{name} must be at least 1 millisecond")

    return {
        "pool_size": values["DB_POOL_SIZE"],
        "max_overflow": values["DB_MAX_OVERFLOW"],
        "pool_timeout": values["DB_POOL_TIMEOUT"],
        "pool_recycle": values["DB_POOL_RECYCLE_SECONDS"],
        "statement_timeout_ms": values["DB_STATEMENT_TIMEOUT_MS"],
        "lock_timeout_ms": values["DB_LOCK_TIMEOUT_MS"],
    }



def create_application_engine(database_url: str, environ=None):
    """Create the bounded application engine using validated pool settings."""
    settings = get_database_pool_settings(environ)
    statement_timeout = settings.pop("statement_timeout_ms")
    lock_timeout = settings.pop("lock_timeout_ms")
    if not database_url.startswith(("postgresql://", "postgresql+")):
        raise ValueError("NKChain application database must use PostgreSQL.")
    return create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args={
            "options": (
                f"-c statement_timeout={statement_timeout} "
                f"-c lock_timeout={lock_timeout}"
            )
        },
        **settings,
    )
