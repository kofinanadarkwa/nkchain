"""Smoke tests for the interactive/direct hybrid terminal entry point."""
import json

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
    assert prompts == ["Select an option:", "Select an option:"]
