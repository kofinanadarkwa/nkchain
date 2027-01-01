"""Safety tests for the standalone funding smoke helper."""

import pytest

from funding_smoke_test import _validated_database_name


@pytest.mark.parametrize(
    "database_name",
    ["nkchain", "nkchain_test", "nkchain_legacy_test", "payments", "nkchain_demo_backup"],
)
def test_funding_smoke_guard_rejects_non_demo_database(database_name):
    url = f"postgresql://user:password@localhost:5432/{database_name}"
    with pytest.raises(ValueError, match="nkchain_demo"):
        _validated_database_name(url, "development", "true")


def test_funding_smoke_guard_requires_explicit_opt_in():
    with pytest.raises(ValueError, match="NKCHAIN_ENABLE_FUNDING_SMOKE_TEST"):
        _validated_database_name(
            "postgresql://user:password@localhost:5432/nkchain_demo",
            "development",
            None,
        )


def test_funding_smoke_guard_rejects_non_postgresql_url():
    with pytest.raises(ValueError, match="PostgreSQL"):
        _validated_database_name("sqlite:///nkchain_demo.db", "development", "true")


def test_funding_smoke_guard_accepts_only_explicitly_enabled_demo_database():
    assert _validated_database_name(
        "postgresql://user:password@localhost:5432/nkchain_demo",
        "development",
        "true",
    ) == "nkchain_demo"



def test_funding_smoke_guard_requires_explicit_development_environment():
    with pytest.raises(ValueError, match="NKCHAIN_ENV"):
        _validated_database_name(
            "postgresql://user:password@localhost:5432/nkchain_demo",
            "production",
            "true",
        )
