
"""
NKChain terminal application.

This module coordinates user interaction with the NKChain API.

It handles menu navigation and collects user input, while
NKChainClient manages HTTP communication and display.py
handles terminal input validation and presentation.

Financial validation and ledger operations remain the
responsibility of the backend.
"""

from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from client.api_client import APIError, NKChainClient
from client.display import ask_amount, ask_int, console, show_data


MENU = [
    ("1", "Create user"),
    ("2", "View users"),
    ("3", "Create account"),
    ("4", "View account details"),
    ("5", "View user's accounts"),
    ("6", "Transfer funds"),
    ("7", "View transaction history"),
    ("0", "Exit"),
]


def show_menu():
    """Displays the available NKChain operations."""
    table = Table(title="NKChain", header_style="bold cyan")
    table.add_column("Option", style="bold")
    table.add_column("Operation")

    for key, label in MENU:
        table.add_row(key, label)

    console.print(Panel(table))


def run():
    """
    Starts the terminal application.

    The API client is created once and reused throughout
    the session. It is closed when the application exits,
    including when an interruption occurs.
    """
    api = NKChainClient()

    actions = {
        "1": create_user,
        "2": view_users,
        "3": create_account,
        "4": view_account,
        "5": view_user_accounts,
        "6": transfer,
        "7": transaction_history,
    }

    try:
        # Check backend availability before presenting the menu.
        api.health()

        while True:
            show_menu()

            choice = Prompt.ask(
                "Select an option",
                choices=[item[0] for item in MENU],
                default="0",
                show_choices=False,
                show_default=False,
            )

            if choice == "0":
                console.print("[bold cyan]Session ended.[/bold cyan]")
                break

            try:
                actions[choice](api)

            except APIError as exc:
                console.print(f"[red]{exc}[/red]")

    except APIError as exc:
        console.print(f"[red]{exc}[/red]")

    except KeyboardInterrupt:
        console.print("\n[yellow]Session interrupted.[/yellow]")

    finally:
        api.close()


def create_user(api):
    """Collects user information and creates a user."""
    username = Prompt.ask("Username").strip()

    if not username:
        console.print("[red]Username cannot be empty.[/red]")
        return

    show_data(api.create_user(username), "User created")


def view_users(api):
    """Displays registered users."""
    show_data(api.list_users(), "Users")


def create_account(api):
    """
    Creates a USER account for an existing user.

    Assets are not selected here because one account
    can hold multiple registered assets.
    """
    user_id = ask_int("User ID")

    show_data(
        api.create_account(user_id),
        "Account created",
    )


def view_account(api):
    """Retrieves and displays an account."""
    account_id = ask_int("Account ID")

    show_data(
        api.get_account(account_id),
        "Account details",
    )


def view_user_accounts(api):
    """Displays all accounts belonging to a user."""
    user_id = ask_int("User ID")

    show_data(
        api.list_user_accounts(user_id),
        "User accounts",
    )


def transfer(api):
    """
    Collects transfer details and submits the request.

    The backend validates account ownership, asset availability,
    amount precision, available balance and ledger consistency.
    """
    sender_id = ask_int("Sender account ID")
    receiver_id = ask_int("Receiver account ID")

    asset = Prompt.ask(
        "Asset symbol",
        default="USDT",
    ).strip().upper()

    if not asset:
        console.print("[red]Asset symbol cannot be empty.[/red]")
        return

    amount = ask_amount("Amount")

    reference = Prompt.ask(
        "Reference (leave blank to generate one)",
        default="",
    ).strip() or None

    result = api.transfer(
        sender_id,
        receiver_id,
        asset,
        amount,
        reference,
    )

    show_data(result, "Transfer result")


def transaction_history(api):
    """Retrieves recent transactions."""
    limit = ask_int("Maximum records (1–500)")

    if limit > 500:
        console.print("[red]Maximum is 500.[/red]")
        return

    show_data(
        api.list_transactions(limit),
        "Transaction history",
    )


if __name__ == "__main__":
    run()
