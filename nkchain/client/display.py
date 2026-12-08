
"""
This module handles terminal input and output for NKChain.

It provides reusable functions for displaying API responses
and validating user input before requests are sent.

Financial rules such as asset precision and available
balance are still enforced by the backend.
"""

from decimal import Decimal, InvalidOperation

from rich.console import Console
from rich.panel import Panel
from rich.table import Table


console = Console()


def format_label(value: str) -> str:
    """
    Converts field names into readable terminal labels.

    Example:
        account_id -> Account Id
    """
    return value.replace("_", " ").title()


def show_data(data, title="NKChain"):
    """
    Displays API response data in a readable format.

    Lists are displayed as tables, dictionaries as panels,
    and other values as plain terminal output.
    """
    if isinstance(data, list):

        if not data:
            console.print("[yellow]No records found.[/yellow]")
            return

        if not all(isinstance(item, dict) for item in data):
            console.print(data)
            return

        keys = list(data[0].keys())

        table = Table(
            title=title,
            header_style="bold cyan",
        )

        for key in keys:
            table.add_column(
                format_label(str(key)),
                overflow="fold",
            )

        for item in data:
            table.add_row(
                *(str(item.get(key, "")) for key in keys)
            )

        console.print(table)

    elif isinstance(data, dict):

        lines = [
            f"[bold]{format_label(str(key))}:[/bold] {value}"
            for key, value in data.items()
        ]

        console.print(
            Panel(
                "\n".join(lines),
                title=title,
                border_style="cyan",
            )
        )

    else:
        console.print(data)


def show_success(message: str):
    """Displays a success message."""
    console.print(f"[green]✓ {message}[/green]")


def ask_int(prompt: str) -> int:
    """
    Repeatedly requests a positive whole number.

    This prevents invalid IDs and limits from being sent
    unnecessarily to the backend.
    """
    while True:
        raw = console.input(
            f"[cyan]{prompt}[/cyan] "
        ).strip()

        try:
            value = int(raw)

            if value > 0:
                return value

        except ValueError:
            pass

        console.print(
            "[red]Enter a positive whole number.[/red]"
        )


def ask_amount(prompt: str) -> str:
    """
    Repeatedly requests a positive finite decimal amount.

    Returns a string rather than a float to preserve
    financial precision when sending JSON requests.

    Asset-specific decimal precision is validated by
    the backend Asset Registry.
    """
    while True:
        raw = console.input(
            f"[cyan]{prompt}[/cyan] "
        ).strip()

        try:
            value = Decimal(raw)

            if value.is_finite() and value > 0:
                return format(value, "f")

        except (InvalidOperation, ValueError):
            pass

        console.print(
            "[red]Enter a valid positive decimal amount.[/red]"
        )
