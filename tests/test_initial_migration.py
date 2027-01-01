"""Regression tests for migration-owned initial schema definitions."""

import ast
from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "20261227_0001_schema_compat_and_integrity.py"
)


def _initial_migration_source():
    source = MIGRATION.read_text(encoding="utf-8")
    return source, ast.parse(source)


def _created_table_names(tree):
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        if (
            isinstance(function, ast.Attribute)
            and isinstance(function.value, ast.Name)
            and function.value.id == "op"
            and function.attr == "create_table"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            names.add(node.args[0].value)
    return names


def test_initial_migration_defines_core_tables_without_orm_metadata():
    source, tree = _initial_migration_source()

    assert "Base.metadata.create_all" not in source
    assert "from app.database.connection import Base" not in source
    assert "from app import models" not in source
    assert {
        "users",
        "accounts",
        "assets",
        "ledger_transactions",
        "ledger_entries",
    } <= _created_table_names(tree)


def test_initial_migration_leaves_later_revision_tables_to_their_revisions():
    _, tree = _initial_migration_source()

    assert not (
        _created_table_names(tree)
        & {
            "audit_logs",
            "revoked_tokens",
            "password_reset_requests",
            "rate_limit_buckets",
            "auth_attempts",
        }
    )


def test_initial_migration_keeps_legacy_schema_additive_compatibility():
    source, _ = _initial_migration_source()

    assert 'if "password_hash" not in user_columns' in source
    assert 'if "role" not in user_columns' in source
    assert 'if "is_verified" not in user_columns' in source
    assert 'if "request_hash" not in transaction_columns' in source
    assert 'if "reversal_of_id" not in transaction_columns' in source
