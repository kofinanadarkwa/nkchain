"""Permission-aware interactive terminal dashboard for NKChain."""

from uuid import uuid4

from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from client.api_client import APIError, NKChainClient
from client.display import ask_amount, ask_int, console, show_data


COMMON_MENU = [
    ("1", "Create my account"),
    ("2", "View an account"),
    ("3", "View my accounts"),
    ("4", "Transfer funds"),
    ("5", "View my transaction history"),
    ("6", "View registered assets"),
]

ADMIN_MENU = [
    ("7", "View users"),
    ("8", "Register an asset"),
    ("9", "Activate / deactivate an asset"),
    ("10", "Reverse a transaction"),
]


def authenticate(api: NKChainClient) -> None:
    """Register or authenticate before exposing account operations."""
    while True:
        mode = Prompt.ask(
            "Choose session action",
            choices=["login", "register"],
            default="login",
        )
        username = Prompt.ask("Username").strip()
        password = Prompt.ask("Password", password=True)

        if mode == "register":
            api.register(username, password)
            console.print("[green]Registration successful. Signing you in...[/green]")

        profile = api.login(username, password)
        console.print(
            f"[green]Authenticated as {profile['username']} "
            f"({profile['role']}).[/green]"
        )
        return


def show_menu(api: NKChainClient) -> list[tuple[str, str]]:
    """Only display privileged operations to verified administrators."""
    options = list(COMMON_MENU)
    profile = api.current_user or {}
    if profile.get("role") == "ADMIN" and profile.get("is_verified") is True:
        options.extend(ADMIN_MENU)
    options.append(("0", "Exit"))
    
    table = Table(
        title=f"NKChain — {profile.get('username', 'Session')}",
        header_style="bold cyan",
    )
    table.add_column("Option", style="bold")
    table.add_column("Operation")
    for key, label in options:
        table.add_row(key, label)
    console.print(Panel(table))
    return options


def run():
    """Start one authenticated client session and release resources on exit."""
    api = NKChainClient()
    try:
        api.health()
        authenticate(api)

        while True:
            options = show_menu(api)
            choice = Prompt.ask(
                "Select an option",
                choices=[item[0] for item in options],
                default="0",
                show_choices=False,
                show_default=False,
            )
            if choice == "0":
                break

            try:
                actions = {
                    "1": create_account,
                    "2": view_account,
                    "3": view_my_accounts,
                    "4": transfer,
                    "5": transaction_history,
                    "6": view_assets,
                    "7": view_users,
                    "8": register_asset,
                    "9": change_asset_status,
                    "10": reverse_transaction,
                }
                actions[choice](api)
            except APIError as exc:
                console.print(f"[red]{exc}[/red]")

        console.print("[bold cyan]Session ended.[/bold cyan]")

    except APIError as exc:
        console.print(f"[red]{exc}[/red]")
    except KeyboardInterrupt:
        console.print("\n[yellow]Session interrupted.[/yellow]")
    finally:
        api.logout()
        api.close()


def create_account(api):
    show_data(api.create_account(), "Account created")


def view_account(api):
    account_id = ask_int("Account ID")
    show_data(api.get_account(account_id), "Account details")


def view_my_accounts(api):
    show_data(api.list_user_accounts(), "My accounts")


def transfer(api):
    sender_id = ask_int("Sender account ID")
    receiver_id = ask_int("Receiver account ID")
    asset = Prompt.ask("Asset symbol").strip().upper()
    amount = ask_amount("Amount")
    reference = Prompt.ask(
        "Idempotency reference (blank generates one)",
        default="",
    ).strip() or str(uuid4())

    console.print(f"[cyan]Transfer reference: {reference}[/cyan]")
    result = api.transfer(sender_id, receiver_id, asset, amount, reference)
    show_data(result, "Transfer result")
    console.print(
        "[dim]Keep the reference if you need to retry this exact transfer.[/dim]"
    )


def transaction_history(api):
    limit = ask_int("Maximum records (1–500)")
    if limit > 500:
        console.print("[red]Maximum is 500.[/red]")
        return
    show_data(api.list_transactions(limit), "My transaction history")


def view_assets(api):
    show_data(api.list_assets(), "Registered assets")


def view_users(api):
    show_data(api.list_users(), "Users")


def register_asset(api):
    symbol = Prompt.ask("Asset symbol").strip().upper()
    name = Prompt.ask("Asset name").strip()
    raw_precision = Prompt.ask("Decimal places (0–18)")
    try:
        precision = int(raw_precision)
    except ValueError:
        console.print("[red]Decimal places must be a whole number.[/red]")
        return
    if not 0 <= precision <= 18:
        console.print("[red]Decimal places must be between 0 and 18.[/red]")
        return
    show_data(api.register_asset(symbol, name, precision), "Asset registered")


def change_asset_status(api):
    symbol = Prompt.ask("Asset symbol").strip().upper()
    action = Prompt.ask("Action", choices=["activate", "deactivate"])
    is_active = action == "activate"
    if not Confirm.ask(f"{action.title()} {symbol}?"):
        return
    show_data(api.set_asset_active(symbol, is_active), "Asset status updated")


def reverse_transaction(api):
    transaction_id = ask_int("Transaction ID to reverse")
    reference = Prompt.ask(
        "Reversal reference",
        default=f"reversal-{uuid4()}",
    ).strip()
    if not reference:
        console.print("[red]A reversal reference is required.[/red]")
        return
    if not Confirm.ask(
        "Post a compensating transaction? The original ledger entries will remain unchanged."
    ):
        return
    show_data(
        api.reverse_transaction(transaction_id, reference),
        "Reversal posted",
    )


if __name__ == "__main__":
    run()
