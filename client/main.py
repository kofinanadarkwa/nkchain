# NKCHAIN FILE SUMMARY
# Purpose: Hybrid Rich dashboard and Typer command-line interface.
# Why this file matters: one HTTP-only client supports human navigation and scripts; local permission checks improve feedback but never replace backend authorization.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""NKChain hybrid terminal: interactive dashboard plus direct Typer commands.

Both interfaces use the same HTTPX adapter. The client is not an authorization
boundary; the API independently checks identity, verification and permissions.
"""
from uuid import uuid4
import json
import typer
from rich.console import Console
from rich.align import Align
from rich.panel import Panel
from rich.prompt import Prompt, Confirm, IntPrompt
from rich.table import Table
from client.api_client import NKChainClient, APIError
from client.session import get_token, save_token, clear_token

console = Console()
OUTPUT_FORMAT = 'table'
app = typer.Typer(name="nkchain", help="NKChain ledger and settlement terminal.",
                  invoke_without_command=True, no_args_is_help=False)
auth_app = typer.Typer(help="Register, authenticate and manage the CLI session.")
accounts_app = typer.Typer(help="Manage your customer accounts.")
transfers_app = typer.Typer(help="Initiate and inspect transfers.")
assets_app = typer.Typer(help="Discover registered assets.")
balances_app = typer.Typer(help="Inspect ledger-derived balances.")
admin_app = typer.Typer(help="Verified-administrator operations.")
admin_assets = typer.Typer(help="Manage the asset registry.")
admin_users = typer.Typer(help="Manage user verification and credentials.")
system_app = typer.Typer(help="System status and version.")
for group, name in [(auth_app,"auth"),(accounts_app,"accounts"),(transfers_app,"transfers"),
                    (assets_app,"assets"),(balances_app,"balances"),(admin_app,"admin"),
                    (system_app,"system")]:
    app.add_typer(group, name=name)
admin_app.add_typer(admin_assets, name="assets")
admin_app.add_typer(admin_users, name="users")


def _api():
    return NKChainClient(token=get_token())


def _run(action, permission: str | None = None):
    """Run a CLI operation after a fresh client-side permission check.

    This check improves discoverability and feedback only. Every API route
    independently enforces authorization and remains the security boundary.
    """
    api = _api()
    try:
        if permission:
            granted = api.permissions().get("permissions", [])
            if permission not in granted:
                raise APIError(
                    f"Permission required: {permission}. "
                    "This operation is not available to the current session."
                )
        result = action(api)
        if result is not None: _show(result)
        return result
    except (APIError, RuntimeError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1)
    finally:
        api.close()


def _show(value, title="NKChain"):
    if OUTPUT_FORMAT == "json":
        console.print(json.dumps(value, default=str, indent=2), markup=False)
        return

    # Transaction inspection gets a readable posting table; all other
    # responses retain the compact generic representation.
    if isinstance(value, dict) and isinstance(value.get("entries"), list):
        summary = {
            key: value.get(key)
            for key in ("id", "reference", "status", "created_at", "reversal_of_id")
        }
        console.print(Panel.fit(str(summary), title="Transaction", border_style="cyan"))

        table = Table(title="Ledger postings", show_lines=True)
        table.add_column("Entry ID", justify="right")
        table.add_column("Account", justify="right")
        table.add_column("Type")
        table.add_column("Asset")
        table.add_column("Debit", justify="right")
        table.add_column("Credit", justify="right")
        for entry in value["entries"]:
            account_id = entry.get("account_id")
            table.add_row(
                str(entry["entry_id"]),
                str(account_id) if account_id is not None else "System",
                str(entry["account_type"]),
                str(entry["asset"]),
                str(entry["debit"]),
                str(entry["credit"]),
            )
        console.print(table)
        return

    console.print(Panel.fit(str(value), title=title, border_style="cyan"))




def _menu(
    title: str,
    options: list[tuple[str, str]],
    *,
    render: bool = True,
) -> str:
    """Return a validated menu choice, optionally rendering the menu first.

    Interactive dashboards render their home menu once and then keep accepting
    choices against the same visible menu. Submenus use the default rendering
    behavior because they represent a distinct navigation level.
    """
    if not options:
        raise ValueError("A menu must contain at least one option.")

    choices = [key.upper() for key, _label in options]

    if render:
        # Keep the menu focused on choices; column labels add unnecessary clutter.
        table = Table(show_header=False, box=None, pad_edge=False)
        table.add_column(style="bold cyan", justify="center", width=8)
        table.add_column(justify="center")
        for key, label in options:
            table.add_row(key, label)

        # Center both the option rows and the complete menu panel in the terminal.
        menu_panel = Panel.fit(table, title=title, border_style="cyan")
        console.print(Align.center(menu_panel))

    while True:
        choice = Prompt.ask("Select an option").strip().upper()
        if choice in choices:
            return choice
        console.print("[yellow]Choose a displayed option.[/yellow]")


def _guest_then_dashboard():
    api = NKChainClient()
    try:
        api.health()
        render_menu = True
        while True:
            choice = _menu(
                "Welcome to NKChain",
                [
                    ("1", "Create profile"),
                    ("2", "Sign in"),
                    ("3", "About"),
                    ("0", "Exit"),
                ],
                render=render_menu,
            )
            render_menu = False
            if choice == "0": return
            if choice == "3":
                _show("Balances are derived from double-entry ledger postings. Transfers are atomic and use stable idempotency references.", "About NKChain")
                continue
            username = Prompt.ask("Username").strip()
            password = Prompt.ask("Password", password=True)
            try:
                if choice == "1":
                    api.register(username, password)
                    console.print("[green]Profile created. Administrator verification is required before financial operations.[/green]")
                else:
                    result = api.login(username, password)
                    save_token(result["access_token"])
                    console.print("[green]Signed in. Session stored in the OS credential manager.[/green]")
                    break
            except (APIError, RuntimeError, ValueError) as exc:
                console.print(f"[red]{exc}[/red]")
    finally:
        api.close()
    _dashboard()


def _dashboard():
    api = _api()
    try:
        try:
            user = api.me()
            permissions = api.permissions()["permissions"]
        except APIError:
            clear_token()
            return False
        # Keep the home screen visible while the user performs multiple operations.
        # Re-render only when the user's verification state changes.
        render_menu = True
        while True:
            if render_menu:
                console.print(Panel(
                    f"Welcome, {user['username']} | "
                    f"{'VERIFIED' if user['is_verified'] else 'PENDING VERIFICATION'}",
                    title="NKChain Financial Operations",
                ))
            if not user["is_verified"]:
                choice = _menu(
                    "Account status",
                    [
                        ("1", "View profile"),
                        ("2", "Refresh verification status"),
                        ("3", "Discover registered assets"),
                        ("0", "Sign out"),
                    ],
                    render=render_menu,
                )
                render_menu = False
                if choice == "0":
                    try: api.logout()
                    except APIError: pass
                    clear_token()
                    return False
                if choice == "1": _show(user, "Profile")
                if choice == "2":
                    was_verified = user["is_verified"]
                    user = api.me()
                    permissions = api.permissions()["permissions"]
                    if user["is_verified"] != was_verified:
                        # Verification changed: rebuild the dashboard using the
                        # newly returned identity and permission set.
                        render_menu = True
                if choice == "3":
                    _show(api.list_assets(), "Registered assets")
                continue
            # Asset discovery is public; only registry mutations require admin permissions.
            modules = ["Asset registry"] + [label for perm, label in [
                ("account:read", "Accounts"),
                ("transfer:create", "Transfers"),
                ("balance:read", "Balances"),
                ("asset:create", "Asset administration"),
                ("user:read", "User administration"),
                ("transaction:reverse", "Transaction reversal"),
                ("audit:read", "Administrative audit log"),
            ] if perm in permissions]
            menu_options = [(str(i), label) for i, label in enumerate(modules, 1)]
            menu_options.extend([
                ("P", "Profile and security"),
                ("0", "Sign out"),
            ])
            choice = _menu(
                "Available operations",
                menu_options,
                render=render_menu,
            )
            render_menu = False
            if choice == "0":
                try: api.logout()
                except (APIError, RuntimeError, ValueError) as exc: console.print(f"[yellow]Revocation warning: {exc}[/yellow]")
                clear_token()
                return False
            if choice.upper() == "P":
                _show({"user":user,"permissions":permissions},"Profile and security")
                continue
            try: selected=modules[int(choice)-1]
            except (ValueError,IndexError):
                console.print("[yellow]Choose a displayed option.[/yellow]"); continue
            try:
                if selected == "Accounts":
                    action = _menu(
                        "Accounts",
                        [
                            ("1", "Create account"),
                            ("2", "List my accounts"),
                            ("3", "View account"),
                            ("0", "Back"),
                        ],
                    )
                    if action=="1" and Confirm.ask("Create an account?",default=False): _show(api.create_account())
                    elif action=="2": _show(api.list_user_accounts())
                    elif action=="3": _show(api.get_account(IntPrompt.ask("Account ID")))
                elif selected == "Transfers":
                    action = _menu(
                        "Transfers",
                        [
                            ("1", "Initiate transfer"),
                            ("2", "Transaction history"),
                            ("3", "Inspect transaction and ledger postings"),
                            ("0", "Back"),
                        ],
                    )
                    if action=="1":
                        sender=IntPrompt.ask("Sender account"); receiver=IntPrompt.ask("Recipient account")
                        asset=Prompt.ask("Asset").upper(); amount=Prompt.ask("Amount")
                        ref=Prompt.ask("Reference",default=f"cli-{uuid4()}")
                        _show({"sender":sender,"receiver":receiver,"asset":asset,"amount":amount,"reference":ref},"Transfer preview")
                        if Confirm.ask("Submit this exact transfer?",default=False): _show(api.transfer(sender,receiver,asset,amount,ref))
                    elif action=="2": _show(api.list_transactions())
                    elif action=="3": _show(api.get_transfer(Prompt.ask("Reference")))
                elif selected == "Balances":
                    _show(api.list_user_accounts(),"My accounts")
                    _show(api.balances(IntPrompt.ask("Account ID")),"Ledger-derived balances")
                elif selected == "Asset registry": _show(api.list_assets())
                elif selected == "Asset administration":
                    action = _menu(
                        "Asset administration",
                        [
                            ("1", "Register new asset"),
                            ("2", "Activate an asset"),
                            ("3", "Deactivate an asset"),
                            ("0", "Back"),
                        ],
                    )
                    if action == "1":
                        symbol = Prompt.ask("Symbol").upper()
                        name = Prompt.ask("Asset name")
                        decimals = IntPrompt.ask("Decimal places", default=6)
                        if Confirm.ask("Register this asset?", default=False):
                            _show(api.register_asset(symbol, name, decimals))
                    elif action == "2":
                        symbol = Prompt.ask("Symbol").upper()
                        if Confirm.ask("Activate " + symbol + "?", default=False):
                            _show(api.set_asset_active(symbol, True))
                    elif action == "3":
                        symbol = Prompt.ask("Symbol").upper()
                        if Confirm.ask("Deactivate " + symbol + "?", default=False):
                            _show(api.set_asset_active(symbol, False))
                elif selected == "Transaction reversal":
                    txid = IntPrompt.ask("Original transaction ID")
                    ref = Prompt.ask("Unique reversal reference", default="reversal-" + str(uuid4()))
                    _show({"transaction_id": txid, "reference": ref}, "Reversal review")
                    if Confirm.ask("Post compensating reversal?", default=False):
                        _show(api.reverse_transaction(txid, ref))
                elif selected == "User administration":
                    _show(api.list_users(),"Users")
                    action = _menu(
                        "User administration",
                        [
                            ("1", "Change user verification"),
                            ("2", "Provision user password"),
                            ("0", "Back"),
                        ],
                    )
                    if action == "1":
                        uid = IntPrompt.ask("User ID")
                        verified = Confirm.ask("Set verified?", default=True)
                        if Confirm.ask(f"Set user {uid} verified={verified}?", default=False):
                            _show(api.verify_user(uid, verified))
                    elif action == "2":
                        uid = IntPrompt.ask("User ID")
                        password = Prompt.ask(
                            "New password (minimum 12 characters)",
                            password=True
                        )
                        confirmation = Prompt.ask("Confirm new password", password=True)
                        if password != confirmation:
                            console.print("[red]Passwords do not match.[/red]")
                        elif len(password) < 12 or len(password) > 128:
                            console.print("[red]Password must contain 12–128 characters.[/red]")
                        elif Confirm.ask(
                            f"Provision a new password for user {uid}?",
                            default=False
                        ):
                            _show(api.set_user_password(uid, password))
                elif selected == "Administrative audit log": _show(api.audit_logs())
            except (APIError,ValueError) as exc:
                console.print(f"[red]{exc}[/red]")
    finally:
        api.close()


@app.callback()
def root(ctx: typer.Context, output: str = typer.Option("table", "--output", case_sensitive=False,
              help="Output format for direct commands: table or json.")):
    """Open the dashboard when no direct command is supplied."""
    global OUTPUT_FORMAT
    if output not in {"table", "json"}:
        raise typer.BadParameter("Choose table or json for --output.")
    OUTPUT_FORMAT = output
    if ctx.invoked_subcommand is None:
        try:
            if get_token():
                _dashboard()
            else:
                _guest_then_dashboard()
        except KeyboardInterrupt:
            console.print("\n[yellow]Session interrupted.[/yellow]")


@auth_app.command("register")
def auth_register(username: str=typer.Option(...,prompt=True),
                  password: str=typer.Option(...,prompt=True,hide_input=True,confirmation_prompt=True)):
    _run(lambda api:api.register(username,password))


@auth_app.command("login")
def auth_login(username: str=typer.Option(...,prompt=True),
               password: str=typer.Option(...,prompt=True,hide_input=True)):
    def action(api):
        result=api.login(username,password); save_token(result["access_token"])
        return {"user":result["user"],"permissions":result["permissions"],"session":"stored securely"}
    _run(action)


@auth_app.command("status")
def auth_status(): _run(lambda api:{"identity":api.me(),"permissions":api.permissions()["permissions"]})


@auth_app.command("logout")
def auth_logout():
    try: _run(lambda api:api.logout())
    finally: clear_token()


@accounts_app.command("create")
def account_create(yes:bool=typer.Option(False,"--yes")):
    if yes or Confirm.ask("Create an account?",default=False): _run(lambda api:api.create_account(), "account:create")


@accounts_app.command("list")
def account_list(): _run(lambda api:api.list_user_accounts(), "account:read")


@accounts_app.command("get")
def account_get(account_id:int): _run(lambda api:api.get_account(account_id), "account:read")


@transfers_app.command("create")
def transfer_create(sender:int=typer.Option(...),receiver:int=typer.Option(...),
                    asset:str=typer.Option(...),amount:str=typer.Option(...),
                    reference:str=typer.Option(...),yes:bool=typer.Option(False,"--yes")):
    def action(api):
        _show({"sender":sender,"receiver":receiver,"asset":asset.upper(),"amount":amount,"reference":reference},"Transfer review")
        if not yes and not Confirm.ask("Submit this transfer?",default=False):
            return {"cancelled":True,"reference":reference}
        return api.transfer(sender,receiver,asset,amount,reference)
    _run(action, "transfer:create")


@transfers_app.command("list")
def transfer_list(limit:int=typer.Option(100,min=1,max=500)): _run(lambda api:api.list_transactions(limit), "transaction:read")


@transfers_app.command("get")
def transfer_get(reference:str): _run(lambda api:api.get_transfer(reference), "transaction:read")


@transfers_app.command("inspect")
def transfer_inspect(reference: str):
    """Inspect a transaction together with its participant-visible ledger postings."""
    _run(lambda api: api.get_transfer(reference), "transaction:read")


@assets_app.command("list")
def asset_list():
    """List publicly discoverable registered assets."""
    _run(lambda api: api.list_assets())


@assets_app.command("get")
def asset_get(symbol: str):
    """Retrieve a publicly discoverable asset by symbol."""
    _run(lambda api: api.get_asset(symbol))


@balances_app.command("get")
def balance_get(account_id:int): _run(lambda api:api.balances(account_id), "balance:read")


@admin_assets.command("register")
def admin_asset_register(symbol:str,name:str,decimals:int=typer.Option(...,min=0,max=18),
                          yes:bool=typer.Option(False,"--yes")):
    if yes or Confirm.ask(f"Register {symbol.upper()}?",default=False):
        _run(lambda api:api.register_asset(symbol,name,decimals), "asset:create")


@admin_assets.command("activate")
def admin_asset_activate(symbol: str, yes: bool = typer.Option(False, "--yes")):
    if yes or Confirm.ask("Activate " + symbol.upper() + "?", default=False):
        _run(lambda api: api.set_asset_active(symbol, True), "asset:activate")


@admin_assets.command("deactivate")
def admin_asset_deactivate(symbol: str, yes: bool = typer.Option(False, "--yes")):
    if yes or Confirm.ask("Deactivate " + symbol.upper() + "?", default=False):
        _run(lambda api: api.set_asset_active(symbol, False), "asset:deactivate")


@admin_users.command("list")
def admin_users_list(): _run(lambda api:api.list_users(), "user:read")


@admin_users.command("verify")
def admin_user_verify(user_id: int, verified: bool=typer.Option(True,"--verified/--unverified"),
                      yes: bool=typer.Option(False,"--yes")):
    if yes or Confirm.ask(f"Set user {user_id} verified={verified}?",default=False):
        _run(lambda api:api.verify_user(user_id,verified), "user:verify")


@admin_users.command("set-password")
def admin_user_password(user_id:int,password:str=typer.Option(...,prompt=True,hide_input=True,confirmation_prompt=True)):
    _run(lambda api:api.set_user_password(user_id,password), "user:credentials")


@admin_app.command("audit-logs")
def admin_audit_logs(limit:int=typer.Option(100,min=1,max=500)): _run(lambda api:api.audit_logs(limit), "audit:read")


@system_app.command("health")
def system_health(): _run(lambda api:api.health())


@system_app.command("version")
def system_version(): _show({"cli_version":"1.0.0"},"NKChain CLI")


@admin_app.command('reverse-transaction')
def admin_reverse_transaction(transaction_id: int, reference: str = typer.Option(..., prompt=True),
                              yes: bool = typer.Option(False, "--yes")):
    if yes or Confirm.ask('Post a compensating reversal?', default=False):
        _run(lambda api: api.reverse_transaction(transaction_id, reference), "transaction:reverse")


if __name__ == "__main__":
    app()
