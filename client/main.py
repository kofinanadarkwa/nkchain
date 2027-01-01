# NKCHAIN FILE SUMMARY
# Purpose: Rich interactive terminal client for customer and administrator workflows.
# Why this file matters: provides a guided HTTP-only interface while FastAPI remains authoritative for permissions and financial rules.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""NKChain interactive terminal client.

The Rich dashboard is the sole user interface. It communicates with FastAPI
through NKChainClient; it never imports backend services or accesses PostgreSQL.
The API independently enforces identity, verification, ownership and permissions.
"""

import sys
from uuid import uuid4

from rich.align import Align
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt, Confirm, IntPrompt
from rich.table import Table
from rich.text import Text

from client.api_client import NKChainClient, APIError, OutcomeUnknownError
from client.session import (
    get_token, save_token, clear_token, save_recovery_receipt,
    get_recovery_receipt, clear_recovery_receipt,
    save_pending_financial_operation, get_pending_financial_operation,
    clear_pending_financial_operation,
)

console = Console()


# Builds an API client using the token held by the OS credential manager. This keeps authenticated client construction consistent across dashboard operations.
def _api():
    return NKChainClient(token=get_token())


# Renders API responses as readable Rich panels and expands transaction entries into a structured posting table. Clear presentation helps users inspect financial evidence without changing backend data.
def _show(value, title="NKChain"):
    """Render an API result as a Rich panel or a readable ledger-posting table."""
    if isinstance(value, dict) and isinstance(value.get("entries"), list):
        summary = {
            key: value.get(key)
            for key in ("id", "reference", "status", "created_at", "reversal_of_id")
        }
        console.print(Panel.fit(Text(str(summary)), title="Transaction", border_style="cyan"))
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
                Text(str(entry["entry_id"])),
                Text(str(account_id) if account_id is not None else "System"),
                Text(str(entry["account_type"])),
                Text(str(entry["asset"])),
                Text(str(entry["debit"])),
                Text(str(entry["credit"])),
            )
        console.print(table)
        return
    console.print(Panel.fit(Text(str(value)), title=title, border_style="cyan"))


# Persists the exact request before submission and retains it whenever the backend outcome cannot be confirmed.
def _submit_financial_operation(api, user_id: int, operation_type: str, payload: dict, *, resuming: bool = False):
    try:
        save_pending_financial_operation(user_id, operation_type, payload)
    except (RuntimeError, ValueError) as exc:
        console.print(Text(str(exc), style="red"))
        return None

    try:
        if operation_type == "transfer":
            result = api.transfer(
                payload["sender_account_id"], payload["receiver_account_id"],
                payload["asset"], payload["amount"], payload["reference"],
            )
        elif operation_type == "funding":
            result = api.fund_user_account(
                payload["account_id"], payload["asset"], payload["amount"],
                payload["reference"],
            )
        elif operation_type == "reversal":
            result = api.reverse_transaction(
                payload["transaction_id"], payload["reference"]
            )
        else:
            raise ValueError("Unsupported financial operation.")
    except OutcomeUnknownError as exc:
        console.print(Text(
            f"{exc} The exact request and reference are saved in the OS credential manager. "
            "Resume this operation from its menu; do not create a replacement reference.",
            style="yellow",
        ))
        return None
    except APIError as exc:
        if resuming or getattr(exc, "status_code", None) == 409:
            console.print(Text(
                f"{exc} The pending request is retained because this response does not establish the outcome of the earlier attempt.",
                style="yellow",
            ))
            return None
        try:
            clear_pending_financial_operation(user_id, operation_type)
        except RuntimeError as cleanup_error:
            console.print(Text(str(cleanup_error), style="yellow"))
        raise

    try:
        clear_pending_financial_operation(user_id, operation_type)
    except RuntimeError as exc:
        console.print(Text(
            f"The operation completed, but its local retry marker could not be cleared: {exc}",
            style="yellow",
        ))
    _show(result)
    return result


# Validates a user's selection against the displayed options and optionally renders the menu. It centralizes navigation input so invalid choices cannot dispatch arbitrary actions.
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


# Completes an approved password reset while keeping the private receipt in the OS credential manager until the password change succeeds.
def _check_recovery_request(api, request_id: int, receipt: str):
    state = api.recovery_status(request_id, receipt)
    while state.get("status") == "PENDING":
        _show(state, "Recovery request")
        if not Confirm.ask("Still pending. Check again?", default=True):
            return
        state = api.recovery_status(request_id, receipt)
    if state.get("reset_token"):
        new_password = Prompt.ask("New password", password=True)
        confirmation = Prompt.ask("Confirm new password", password=True)
        if new_password != confirmation:
            console.print("[red]Passwords do not match. Check the request again to rotate and retrieve a fresh token.[/red]")
            return
        api.complete_password_reset(state["reset_token"], new_password, confirmation)
        clear_recovery_receipt(request_id)
        console.print("[green]Password changed. Sign in with the new password.[/green]")
    elif state.get("status") in ("REJECTED", "EXPIRED"):
        clear_recovery_receipt(request_id)
        console.print(Text(f"The recovery request is {state['status'].lower()}. Submit a new request if needed.", style="yellow"))


# Runs the unauthenticated welcome flow, supports registration or sign-in, persists a successful login token, and then enters the authenticated dashboard. It keeps guest actions separate from verified financial operations.
def _guest_then_dashboard():
    """Run registration, sign-in and account recovery before authentication."""
    api = NKChainClient()
    try:
        api.health()
        render_menu = True
        while True:
            choice = _menu(
                "Welcome to NKChain",
                [
                    ("1", "Create account"),
                    ("2", "Sign in"),
                    ("3", "Account recovery"),
                    ("4", "About NKChain"),
                    ("0", "Exit"),
                ],
                render=render_menu,
            )
            render_menu = False
            if choice == "0":
                return
            if choice == "1":
                registration_choice = _menu(
                    "Create account",
                    [
                        ("1", "Create a normal user account"),
                        ("0", "Back to welcome menu"),
                    ],
                )
                if registration_choice == "0":
                    continue
                # Public self-registration always creates a normal customer.
                choice = "1"
            if choice == "3":
                recovery_choice = _menu(
                    "Account recovery",
                    [
                        ("1", "Submit password recovery request"),
                        ("2", "Check recovery request status"),
                        ("0", "Back to welcome menu"),
                    ],
                )
                if recovery_choice == "0":
                    continue
                if recovery_choice == "1":
                    username = Prompt.ask("Username").strip()
                    phrase = Prompt.ask("Password reset phrase", password=True)
                    try:
                        submitted = api.request_password_recovery(username, phrase)
                        if "request_id" not in submitted:
                            console.print("[yellow]If the supplied recovery details are valid, a request can be submitted.[/yellow]")
                            continue
                        request_id = submitted["request_id"]
                        receipt = submitted["receipt"]
                        try:
                            save_recovery_receipt(request_id, receipt)
                            console.print("[green]Recovery request submitted. Its private receipt is saved in the OS credential manager; administrators cannot see it.[/green]")
                        except RuntimeError:
                            console.print("[yellow]Recovery request submitted, but the OS credential store is unavailable. Keep this private receipt safe:[/yellow]")
                            console.print(Text(receipt))
                        console.print(f"Request ID: {request_id}")
                        if Confirm.ask("Check the administrator's decision now?", default=True):
                            _check_recovery_request(api, request_id, receipt)
                    except (APIError, RuntimeError, ValueError) as exc:
                        console.print(Text(str(exc), style="red"))
                    continue
                if recovery_choice == "2":
                    request_id = IntPrompt.ask("Recovery request ID")
                    receipt = get_recovery_receipt(request_id)
                    if not receipt:
                        console.print("[yellow]No private receipt for that request is stored in this OS credential manager.[/yellow]")
                        receipt = Prompt.ask("Enter the private recovery receipt", password=True)
                        if not receipt:
                            continue
                    try:
                        _check_recovery_request(api, request_id, receipt)
                    except (APIError, RuntimeError, ValueError) as exc:
                        console.print(Text(str(exc), style="red"))
                    continue
            if choice == "4":
                _show(
                    "Balances are derived from double-entry ledger postings. "
                    "Transfers are atomic and use stable idempotency references.",
                    "About NKChain",
                )
                continue
            username = Prompt.ask("Username").strip()
            password = Prompt.ask("Password", password=True)
            try:
                if choice == "1":
                    phrase = Prompt.ask(
                        "Create a private password reset phrase (at least 10 characters)",
                        password=True,
                    )
                    phrase_confirm = Prompt.ask("Confirm password reset phrase", password=True)
                    if phrase != phrase_confirm:
                        console.print("[red]Recovery phrases do not match.[/red]")
                        continue
                    if len(phrase) < 10:
                        console.print("[red]Recovery phrase must contain at least 10 characters.[/red]")
                        continue
                    api.register(username, password, phrase)
                    console.print("[green]Account created. Store your recovery phrase securely. Administrators cannot retrieve it.[/green]")
                    continue
                result = api.login(username, password)
                save_token(result["access_token"])
                console.print("[green]Signed in. Session stored in the OS credential manager.[/green]")
                break
            except (APIError, RuntimeError, ValueError) as exc:
                console.print(Text(str(exc), style="red"))
    finally:
        api.close()
    _dashboard()

# Loads the current profile and permissions, then routes the user through customer or administrator workflows. It refreshes identity after verification changes and relies on backend authorization for every operation.
def _dashboard():
    api = _api()
    try:
        try:
            user = api.me()
            permissions = api.permissions()["permissions"]
        except APIError as exc:
            if exc.status_code == 401:
                clear_token()
                console.print("[yellow]Your session has expired. Please sign in again.[/yellow]")
                return "expired"
            # A transport or service failure says nothing about token validity.
            # Preserve the credential so the user can retry when the API returns.
            console.print(Text(f"Unable to restore your session: {exc}", style="yellow"))
            return "unavailable"
        # Keep the home screen visible while the user performs multiple operations.
        # Re-render only when the user's verification state changes.
        render_menu = True
        while True:
            if render_menu:
                console.print(Panel(
                    Text(f"Welcome, {user['username']} | "
                         f"{'VERIFIED' if user['is_verified'] else 'PENDING VERIFICATION'}"),
                    title=("NKChain Administrator Dashboard" if user.get("role") == "ADMIN" else "NKChain Customer Dashboard"),
                ))
            if not user["is_verified"]:
                choice = _menu(
                    "Account pending verification",
                    [
                        ("1", "View my profile"),
                        ("2", "Refresh verification status"),
                        ("3", "Browse asset registry"),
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
            customer_modules = [
                ("account:read", "Accounts"),
                ("transfer:create", "Transfers"),
                ("balance:read", "Balances"),
            ]
            administrative_modules = [
                ("asset:create", "Asset administration"),
                ("user:read", "User administration"),
                ("funding:create", "System funding"),
                ("transaction:reverse", "Transaction reversals"),
                ("password-reset:review", "Password recovery requests"),
                ("audit:read", "Administrative audit log"),
            ]
            modules = (
                [label for perm, label in customer_modules if perm in permissions]
                + ["Asset registry"]
                + [label for perm, label in administrative_modules if perm in permissions]
            )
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
                except (APIError, RuntimeError, ValueError) as exc: console.print(Text(f"Revocation warning: {exc}", style="yellow"))
                clear_token()
                return False
            if choice.upper() == "P":
                action = _menu("Profile and security", [
                    ("1", "View profile and permissions"),
                    ("2", "Set or update recovery phrase"),
                    ("0", "Back"),
                ])
                if action == "1":
                    _show({"user":user,"permissions":permissions},"Profile and security")
                elif action == "2":
                    current_password = Prompt.ask("Current password", password=True)
                    phrase = Prompt.ask("New private recovery phrase (at least 10 characters)", password=True)
                    confirmation = Prompt.ask("Confirm recovery phrase", password=True)
                    if phrase != confirmation:
                        console.print("[red]Recovery phrases do not match.[/red]")
                    elif len(phrase) < 10:
                        console.print("[red]Recovery phrase must contain at least 10 characters.[/red]")
                    elif Confirm.ask("Save this recovery phrase and invalidate existing sessions?", default=False):
                        _show(api.update_recovery_phrase(current_password, phrase), "Recovery phrase")
                        clear_token()
                        console.print("[yellow]Sign in again with your password.[/yellow]")
                        return False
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
                            ("2", "View my accounts"),
                            ("3", "View account details"),
                            ("0", "Back"),
                        ],
                    )
                    if action=="1" and Confirm.ask("Create an account?",default=False): _show(api.create_account())
                    elif action=="2": _show(api.list_user_accounts())
                    elif action=="3": _show(api.get_account(IntPrompt.ask("Account ID")))
                elif selected == "Transfers":
                    pending_transfer = get_pending_financial_operation(user["id"], "transfer")
                    if pending_transfer:
                        _show(pending_transfer, "Transfer awaiting outcome confirmation")
                        action = _menu("Unresolved transfer", [
                            ("1", "Retry the exact same transfer"),
                            ("2", "Check the original reference"),
                            ("0", "Back"),
                        ])
                        if action == "1":
                            _submit_financial_operation(api, user["id"], "transfer", pending_transfer, resuming=True)
                        elif action == "2":
                            existing = api.get_transfer(pending_transfer["reference"])
                            clear_pending_financial_operation(user["id"], "transfer")
                            _show(existing, "Confirmed transfer")
                        continue

                    action = _menu(
                        "Transfers",
                        [
                            ("1", "Make a transfer"),
                            ("2", "View transaction history"),
                            ("3", "View transaction details and ledger postings"),
                            ("0", "Back"),
                        ],
                    )
                    if action == "1":
                        sender = IntPrompt.ask("Sender account")
                        receiver = IntPrompt.ask("Recipient account")
                        asset = Prompt.ask("Asset").strip().upper()
                        amount = Prompt.ask("Amount").strip()
                        reference = Prompt.ask("Reference", default=f"cli-{uuid4()}").strip()
                        payload = {
                            "sender_account_id": sender,
                            "receiver_account_id": receiver,
                            "asset": asset,
                            "amount": amount,
                            "reference": reference,
                        }
                        _show(payload, "Transfer preview")
                        if Confirm.ask("Submit this exact transfer?", default=False):
                            _submit_financial_operation(api, user["id"], "transfer", payload)
                    elif action == "2":
                        _show(api.list_transactions())
                    elif action == "3":
                        _show(api.get_transfer(Prompt.ask("Reference")))
                elif selected == "Balances":
                    _show(api.list_user_accounts(),"My accounts")
                    _show(api.balances(IntPrompt.ask("Account ID")),"Ledger-derived balances")
                elif selected == "Asset registry": _show(api.list_assets())
                elif selected == "Asset administration":
                    action = _menu(
                        "Asset administration",
                        [
                            ("1", "Register new asset"),
                            ("2", "Activate asset"),
                            ("3", "Deactivate asset"),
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
                elif selected == "System funding":
                    pending_funding = get_pending_financial_operation(user["id"], "funding")
                    if pending_funding:
                        _show(pending_funding, "Funding awaiting outcome confirmation")
                        action = _menu("Unresolved system funding", [
                            ("1", "Retry the exact same funding request"),
                            ("0", "Back"),
                        ])
                        if action == "1":
                            _submit_financial_operation(api, user["id"], "funding", pending_funding, resuming=True)
                        continue

                    fundable_accounts = api.list_fundable_accounts()
                    _show(fundable_accounts, "Customer accounts eligible for funding")
                    if not fundable_accounts:
                        console.print("[yellow]No customer accounts are available for funding.[/yellow]")
                        continue
                    account_id = IntPrompt.ask("Customer account ID")
                    selected_account = next(
                        (row for row in fundable_accounts if row["account_id"] == account_id),
                        None,
                    )
                    if selected_account is None:
                        console.print("[red]Choose an account ID from the displayed customer account list.[/red]")
                        continue
                    asset = Prompt.ask("Registered asset symbol").strip().upper()
                    amount = Prompt.ask("Funding amount")
                    reference = Prompt.ask("Unique funding reference", default="funding-" + str(uuid4()))
                    _show({
                        "account_id": account_id,
                        "customer": selected_account["username"],
                        "asset": asset,
                        "amount": amount,
                        "reference": reference,
                        "source": "EXTERNAL_FUNDING system account",
                    }, "System funding review")
                    if Confirm.ask("Post this funding transaction?", default=False):
                        _submit_financial_operation(api, user["id"], "funding", {
                            "account_id": account_id,
                            "asset": asset,
                            "amount": amount,
                            "reference": reference,
                        })
                elif selected == "Transaction reversals":
                    pending_reversal = get_pending_financial_operation(user["id"], "reversal")
                    if pending_reversal:
                        _show(pending_reversal, "Reversal awaiting outcome confirmation")
                        action = _menu("Unresolved reversal", [
                            ("1", "Retry the exact same reversal"),
                            ("2", "Check the original reversal reference"),
                            ("0", "Back"),
                        ])
                        if action == "1":
                            _submit_financial_operation(
                                api, user["id"], "reversal", pending_reversal, resuming=True
                            )
                        elif action == "2":
                            existing = api.get_transfer(pending_reversal["reference"])
                            clear_pending_financial_operation(user["id"], "reversal")
                            _show(existing, "Confirmed reversal")
                        continue
                    txid = IntPrompt.ask("Original transaction ID")
                    ref = Prompt.ask("Unique reversal reference", default="reversal-" + str(uuid4()))
                    payload = {"transaction_id": txid, "reference": ref}
                    _show(payload, "Reversal review")
                    if Confirm.ask("Post compensating reversal?", default=False):
                        _submit_financial_operation(api, user["id"], "reversal", payload)
                elif selected == "User administration":
                    action = _menu(
                        "User administration",
                        [
                            ("1", "View registered users"),
                            ("2", "Change user verification status"),
                            ("0", "Back to dashboard"),
                        ],
                    )
                    if action == "1":
                        _show(api.list_users(), "Registered users")
                    elif action == "2":
                        uid = IntPrompt.ask("User ID")
                        verified = Confirm.ask("Set verified?", default=True)
                        if Confirm.ask(f"Set user {uid} verified={verified}?", default=False):
                            _show(api.verify_user(uid, verified))

                elif selected == "Password recovery requests":
                    requests = api.list_password_reset_requests()
                    _show(requests, "Pending password recovery requests")
                    if requests:
                        request_id = IntPrompt.ask("Request ID to review")
                        if any(item["request_id"] == request_id for item in requests):
                            approved = Confirm.ask("Approve this password reset request?", default=False)
                            if Confirm.ask(("Approve" if approved else "Reject") + f" request {request_id}?", default=False):
                                _show(api.decide_password_reset(request_id, approved), "Recovery decision")
                elif selected == "Administrative audit log": _show(api.audit_logs())
            except (APIError, RuntimeError, ValueError) as exc:
                console.print(Text(str(exc), style="red"))
    finally:
        api.close()


# Starts the interactive-only terminal application, selecting the guest or authenticated entry point from the stored session. It rejects legacy direct-command arguments so the supported interface remains unambiguous.
def main():
    """Start the interactive dashboard and reject removed command syntax."""
    if len(sys.argv) > 1:
        console.print(
            "[red]NKChain now supports interactive mode only. "
            "Run 'nkchain' or 'python -m client.main' without arguments.[/red]"
        )
        raise SystemExit(2)
    try:
        if get_token():
            dashboard_result = _dashboard()
            if dashboard_result == "expired":
                _guest_then_dashboard()
        else:
            _guest_then_dashboard()
    except KeyboardInterrupt:
        console.print("\n[yellow]Session interrupted.[/yellow]")
    except (APIError, RuntimeError, ValueError) as exc:
        # Keep failures from the API boundary and OS credential manager inside
        # the interactive application instead of exposing a Python traceback.
        console.print(Text(f"NKChain could not complete that action: {exc}", style="red"))


if __name__ == "__main__":
    main()
