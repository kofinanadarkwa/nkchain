# NKCHAIN FILE SUMMARY
# Purpose: Interactive and direct CLI behavior tests.
# Why this file matters: protects user-facing navigation and command behavior without moving backend authority into the terminal.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Smoke tests for the interactive/direct hybrid terminal entry point."""
import json
import pytest

from typer.testing import CliRunner

import client.main as cli
from client.main import app

runner = CliRunner()


def test_cli_help_lists_command_groups():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "accounts" in result.stdout
    assert "transfers" in result.stdout
    assert "admin" in result.stdout


def test_cli_system_version_supports_json_output():
    result = runner.invoke(app, ["--output", "json", "system", "version"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["cli_version"] == "1.0.0"


def test_direct_command_stops_before_action_without_required_permission(monkeypatch):
    calls = {"permissions": 0, "create": 0}

    class FakeClient:
        def __init__(self, token=None):
            pass

        def permissions(self):
            calls["permissions"] += 1
            return {"permissions": ["account:read"]}

        def create_account(self):
            calls["create"] += 1

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    monkeypatch.setattr(cli, "get_token", lambda: "valid-session-token")

    result = runner.invoke(app, ["accounts", "create", "--yes"])

    assert result.exit_code == 1
    assert "Permission required: account:create" in result.output
    assert calls == {"permissions": 1, "create": 0}


def test_direct_command_runs_when_session_has_required_permission(monkeypatch):
    calls = {"create": 0}

    class FakeClient:
        def __init__(self, token=None):
            pass

        def permissions(self):
            return {"permissions": ["account:create"]}

        def create_account(self):
            calls["create"] += 1
            return {"id": 8}

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    monkeypatch.setattr(cli, "get_token", lambda: "valid-session-token")

    result = runner.invoke(app, ["--output", "json", "accounts", "create", "--yes"])

    assert result.exit_code == 0
    assert calls["create"] == 1
    assert json.loads(result.stdout)["id"] == 8



def test_interactive_menu_renders_choices_vertically(monkeypatch):
    """Every interactive choice is rendered as its own Rich table row."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=80, force_terminal=True))
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: "2")

    selected = cli._menu(
        "Welcome to NKChain",
        [
            ("1", "Create profile"),
            ("2", "Sign in"),
            ("0", "Exit"),
        ],
    )

    rendered = output.getvalue()
    assert selected == "2"
    assert "Create profile" in rendered
    assert "Sign in" in rendered
    assert "Exit" in rendered
    assert "Welcome to NKChain" in rendered
    assert "Welcome menu" not in rendered
    assert "Option" not in rendered
    assert "Action" not in rendered
    assert rendered.index("Create profile") < rendered.index("Sign in") < rendered.index("Exit")

    # The centered menu should leave substantial left padding before its first option.
    first_option_line = next(
        line for line in rendered.splitlines() if "Create profile" in line
    )
    assert len(first_option_line) - len(first_option_line.lstrip()) > 10


def test_interactive_menu_reprompts_for_invalid_choice(monkeypatch):
    """Invalid input is rejected without adding choices/defaults to the prompt."""
    prompts = []

    def fake_prompt(prompt, **kwargs):
        prompts.append(prompt)
        return "invalid" if len(prompts) == 1 else "1"

    monkeypatch.setattr(cli.Prompt, "ask", fake_prompt)

    selected = cli._menu("Test menu", [("1", "Continue")])

    assert selected == "1"
    assert prompts == ["Select an option", "Select an option"]



def test_guest_home_menu_is_rendered_once(monkeypatch):
    """The unauthenticated welcome menu remains visible across selections."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=100))
    choices = iter(["3", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))

    class FakeClient:
        def health(self):
            return {"status": "ok"}

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)

    cli._guest_then_dashboard()

    rendered = output.getvalue()
    assert rendered.count("Welcome to NKChain") == 1
    assert "Balances are derived from double-entry ledger postings" in rendered


def test_unverified_dashboard_home_menu_is_rendered_once(monkeypatch):
    """Profile and asset discovery do not redraw the pending-verification menu."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    choices = iter(["1", "3", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))
    monkeypatch.setattr(cli, "clear_token", lambda: None)

    class FakeClient:
        def __init__(self, token=None):
            pass

        def me(self):
            return {
                "id": 3,
                "username": "pending_customer",
                "role": "CUSTOMER",
                "is_verified": False,
                "is_admin": False,
            }

        def permissions(self):
            return {"permissions": ["profile:read"]}

        def list_assets(self):
            return [{"symbol": "SMOKE"}]

        def logout(self):
            return None

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    monkeypatch.setattr(cli, "get_token", lambda: "test-token")

    assert cli._dashboard() is False

    rendered = output.getvalue()
    assert rendered.count("NKChain Financial Operations") == 1
    assert rendered.count("Account status") == 1
    assert "pending_customer" in rendered
    assert "SMOKE" in rendered


def test_unverified_dashboard_rerenders_when_verification_changes(monkeypatch):
    """A refreshed verification change rebuilds the menu with new permissions."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    choices = iter(["2", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))
    monkeypatch.setattr(cli, "clear_token", lambda: None)

    class FakeClient:
        def __init__(self, token=None):
            self.me_calls = 0

        def me(self):
            self.me_calls += 1
            return {
                "id": 3,
                "username": "pending_customer",
                "role": "CUSTOMER",
                "is_verified": self.me_calls > 1,
                "is_admin": False,
            }

        def permissions(self):
            return {"permissions": ["profile:read", "account:read"]}

        def logout(self):
            return None

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    monkeypatch.setattr(cli, "get_token", lambda: "test-token")

    assert cli._dashboard() is False

    rendered = output.getvalue()
    assert rendered.count("NKChain Financial Operations") == 2
    assert "Account status" in rendered
    assert "Available operations" in rendered
    assert "Accounts" in rendered


@pytest.mark.parametrize(
    ("role", "is_admin"),
    [("CUSTOMER", False), ("ADMIN", True)],
)
def test_verified_dashboard_home_menu_is_rendered_once(monkeypatch, role, is_admin):
    """Verified customer/admin home menus stay visible while actions run."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    # Asset registry, profile/security, then sign out.
    choices = iter(["1", "P", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))
    monkeypatch.setattr(cli, "clear_token", lambda: None)

    class FakeClient:
        def __init__(self, token=None):
            pass

        def me(self):
            return {
                "id": 2,
                "username": "verified_admin",
                "role": role,
                "is_verified": True,
                "is_admin": is_admin,
            }

        def permissions(self):
            permissions = [
                "account:read",
                "transfer:create",
                "balance:read",
                "profile:read",
            ]
            if is_admin:
                permissions.extend([
                    "asset:create",
                    "user:read",
                    "transaction:reverse",
                    "audit:read",
                ])
            return {"permissions": permissions}

        def list_assets(self):
            return [{"symbol": "SMOKE"}]

        def logout(self):
            return None

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    monkeypatch.setattr(cli, "get_token", lambda: "test-token")

    assert cli._dashboard() is False

    rendered = output.getvalue()
    assert rendered.count("NKChain Financial Operations") == 1
    assert rendered.count("Available operations") == 1
    if is_admin:
        assert "Asset administration" in rendered
        assert "User administration" in rendered
        assert "Administrative audit log" in rendered
    else:
        assert "Asset administration" not in rendered
        assert "User administration" not in rendered
        assert "Administrative audit log" not in rendered



def test_transaction_inspection_renders_ledger_postings(monkeypatch):
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=120))
    monkeypatch.setattr(cli, "OUTPUT_FORMAT", "table")

    cli._show(
        {
            "id": 12,
            "reference": "inspection-001",
            "status": "COMPLETED",
            "created_at": "2026-12-28T08:00:00+00:00",
            "reversal_of_id": None,
            "entries": [
                {
                    "entry_id": 31,
                    "account_id": 2,
                    "account_type": "USER",
                    "asset": "USDT",
                    "debit": "0E-18",
                    "credit": "12.345678000000000000",
                },
                {
                    "entry_id": 32,
                    "account_id": 3,
                    "account_type": "USER",
                    "asset": "USDT",
                    "debit": "12.345678000000000000",
                    "credit": "0E-18",
                },
            ],
        }
    )

    rendered = output.getvalue()
    assert "Ledger postings" in rendered
    assert "inspection-001" in rendered
    assert "12.345678000000000000" in rendered
    assert "Entry ID" in rendered
    assert "Credit" in rendered
    assert "Debit" in rendered



def test_transfers_help_exposes_transaction_inspection():
    result = runner.invoke(app, ["transfers", "--help"])
    assert result.exit_code == 0
    assert "get" in result.stdout
    assert "inspect" in result.stdout
