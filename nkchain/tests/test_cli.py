"""Smoke tests for the interactive/direct hybrid terminal entry point."""
import json
from typer.testing import CliRunner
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
