
from uuid import uuid4

from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from client.api_client import APIError, NKChainClient
from client.display import ask_amount, ask_int, console, show_data


MENU = [
    ("1", "Create user"),
    ("2", "View users"),
    ("3", "Create wallet"),
    ("4", "View wallet details"),
    ("5", "Check wallet balance"),
    ("6", "Transfer funds"),
    ("7", "View transaction history"),
    ("8", "View ledger entries"),
    ("9", "Fund wallet (development/demo)"),
    ("0", "Exit"),
]


def show_menu():
    table = Table(title="NKChain", header_style="bold cyan")
    table.add_column("Option", style="bold")
    table.add_column("Operation")

    for key, label in MENU:
        table.add_row(key, label)

    console.print(Panel(table))


def run():
    api = NKChainClient()

    try:
        # Check backend availability without displaying connection details.
        api.health()

    except APIError as exc:
        console.print(f"[red]{exc}[/red]")
        api.close()
        return

    actions = {
        "1": create_user,
        "2": view_users,
        "3": create_wallet,
        "4": view_wallet,
        "5": check_balance,
        "6": transfer,
        "7": transaction_history,
        "8": ledger_entries,
        "9": fund,
    }

    try:
        while True:
            show_menu()

            choice = Prompt.ask(
                "Select an option",
                choices = [x[0] for x in MENU],
                default = "0",
                show_choices = False,
                show_default = False,
            )

            if choice == "0":
                console.print("[bold cyan]Session ended.[/bold cyan]")
                break

            try:
                actions[choice](api)

            except APIError as exc:
                console.print(f"[red]{exc}[/red]")

            except KeyboardInterrupt:
                console.print("\n[yellow]Operation cancelled.[/yellow]")

    finally:
        api.close()


def create_user(api):
    username = Prompt.ask("Username").strip()

    if not username:
        console.print("[red]Username cannot be empty.[/red]")
        return

    show_data(api.create_user(username), "User created")


def view_users(api):
    show_data(api.list_users(), "Users")


def create_wallet(api):
    user_id = ask_int("User ID")
    asset = Prompt.ask("Asset symbol", default="USDT").strip().upper()
    show_data(api.create_wallet(user_id, asset), "Wallet created")


def view_wallet(api):
    wallet_id = ask_int("Wallet ID")
    show_data(api.get_wallet(wallet_id), "Wallet details")


def check_balance(api):
    wallet_id = ask_int("Wallet ID")
    show_data(api.get_balance(wallet_id), "Ledger-derived wallet balance")


def transfer(api):
    sender = ask_int("Sender wallet ID")
    receiver = ask_int("Receiver wallet ID")
    asset = Prompt.ask("Asset", default="USDT").strip().upper()
    amount = ask_amount("Amount")
    reference = Prompt.ask(
        "Reference (leave blank to generate one)",
        default=""
    ).strip() or None

    result = api.transfer(sender, receiver, asset, amount, reference)
    show_data(result, "Transfer result")


def transaction_history(api):
    limit = ask_int("Maximum records (1–500)")

    if limit > 500:
        console.print("[red]Maximum is 500.[/red]")
        return

    show_data(api.list_transactions(limit), "Transaction history")


def ledger_entries(api):
    raw_wallet = Prompt.ask(
        "Filter by wallet ID (blank for all)",
        default=""
    ).strip()

    raw_tx = Prompt.ask(
        "Filter by transaction ID (blank for all)",
        default=""
    ).strip()

    try:
        wallet_id = int(raw_wallet) if raw_wallet else None
        transaction_id = int(raw_tx) if raw_tx else None

        if wallet_id is not None and wallet_id <= 0:
            raise ValueError

        if transaction_id is not None and transaction_id <= 0:
            raise ValueError

    except ValueError:
        console.print("[red]IDs must be positive whole numbers.[/red]")
        return

    show_data(
        api.list_ledger_entries(wallet_id, transaction_id),
        "Ledger entries"
    )


def fund(api):
    console.print(
        "[yellow]Development/demo only: "
        "this endpoint creates ledger funding entries.[/yellow]"
    )

    wallet_id = ask_int("Wallet ID")
    amount = ask_amount("Funding amount")
    reference = Prompt.ask(
        "Unique funding reference",
        default=f"demo-fund-{uuid4()}"
    )

    show_data(api.fund_wallet(wallet_id, amount, reference), "Funding result")


if __name__ == "__main__":
    run()
