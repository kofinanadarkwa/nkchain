# NKCHAIN FILE SUMMARY
# Purpose: Interactive CLI behavior tests.
# Why this file matters: protects guided navigation and user-facing workflows without moving backend authority into the terminal.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Regression tests for the Rich interactive terminal entry point."""
import pytest

import client.main as cli


# Verifies the interactive menu presents choices in the intended readable vertical layout.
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
            ("1", "Create account"),
            ("2", "Sign in"),
            ("0", "Exit"),
        ],
    )

    rendered = output.getvalue()
    assert selected == "2"
    assert "Create account" in rendered
    assert "Sign in" in rendered
    assert "Exit" in rendered
    assert "Welcome to NKChain" in rendered
    assert "Welcome menu" not in rendered
    assert "Option" not in rendered
    assert "Action" not in rendered
    assert rendered.index("Create account") < rendered.index("Sign in") < rendered.index("Exit")

    # The centered menu should leave substantial left padding before its first option.
    first_option_line = next(
        line for line in rendered.splitlines() if "Create account" in line
    )
    assert len(first_option_line) - len(first_option_line.lstrip()) > 10


# Verifies invalid menu input is rejected and the user is prompted again rather than dispatching an unknown action.
def test_interactive_menu_reprompts_for_invalid_choice(monkeypatch):
    """Invalid input is rejected without adding choices/defaults to the prompt."""
    prompts = []

    # Supplies deterministic menu input for the test without requiring an interactive terminal.
    def fake_prompt(prompt, **kwargs):
        prompts.append(prompt)
        return "invalid" if len(prompts) == 1 else "1"

    monkeypatch.setattr(cli.Prompt, "ask", fake_prompt)

    selected = cli._menu("Test menu", [("1", "Continue")])

    assert selected == "1"
    assert prompts == ["Select an option", "Select an option"]



# Verifies the guest home menu remains visible while the guest flow processes multiple selections.
def test_guest_home_menu_is_rendered_once(monkeypatch):
    """The unauthenticated welcome menu remains visible across selections."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=100))
    choices = iter(["4", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))

    # Acts as a deterministic stand-in for NKChainClient so dashboard navigation can be tested without network calls or a running backend.
    class FakeClient:
        # Returns a successful fake liveness response so the guest-flow test can focus on menu behavior.
        def health(self):
            return {"status": "ok"}

        # Provides a no-op cleanup method matching the real client interface.
        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)

    cli._guest_then_dashboard()

    rendered = output.getvalue()
    assert rendered.count("Welcome to NKChain") == 1
    assert "Balances are derived from double-entry ledger postings" in rendered


# Verifies password recovery is grouped under the Account recovery path, not presented as new-user onboarding.
def test_guest_menu_groups_recovery_under_existing_account(monkeypatch):
    """Recovery actions appear only after the visitor selects Account recovery."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    choices = iter(["3", "0", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))

    class FakeClient:
        def health(self):
            return {"status": "ok"}

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)

    cli._guest_then_dashboard()

    rendered = output.getvalue()
    assert "Sign in" in rendered
    assert "Account recovery" in rendered
    assert "Submit password recovery request" in rendered
    assert "Check recovery request status" in rendered
    assert rendered.index("Sign in") < rendered.index("Account recovery")
    assert rendered.index("Welcome to NKChain") < rendered.index("Account recovery")


# Verifies Sign in is a direct welcome-menu action rather than an item inside the Account recovery submenu.
def test_guest_sign_in_is_direct_welcome_action(monkeypatch):
    """Selecting Sign in authenticates without opening the recovery submenu."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    choices = iter(["2", "demo_user", "demo-password"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))
    monkeypatch.setattr(cli, "save_token", lambda token: None)
    monkeypatch.setattr(cli, "_dashboard", lambda: False)

    class FakeClient:
        def health(self):
            return {"status": "ok"}

        def login(self, username, password):
            assert username == "demo_user"
            assert password == "demo-password"
            return {"access_token": "test-token"}

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    cli._guest_then_dashboard()

    rendered = output.getvalue()
    assert "Signed in." in rendered
    assert "Account recovery" in rendered
    assert "Submit password recovery request" not in rendered


# Verifies the password-recovery submission option invokes the recovery API rather than sign-in or About.
def test_guest_recovery_submission_routes_to_recovery_api(monkeypatch):
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    choices = iter(["3", "1", "demo_user", "a-long-private-recovery-phrase", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))
    calls = []

    class FakeClient:
        def health(self):
            return {"status": "ok"}

        def request_password_recovery(self, username, phrase):
            calls.append((username, phrase))
            return {"status": "PENDING"}

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    cli._guest_then_dashboard()

    assert calls == [("demo_user", "a-long-private-recovery-phrase")]
    assert "If the supplied recovery details are valid" in output.getvalue()


# Verifies the recovery-status option retrieves the requester's private receipt and checks that request.
def test_guest_recovery_status_routes_to_status_handler(monkeypatch):
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    choices = iter(["3", "2", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))
    monkeypatch.setattr(cli.IntPrompt, "ask", lambda *args, **kwargs: 17)
    monkeypatch.setattr(cli, "get_recovery_receipt", lambda request_id: "private-receipt")
    checked = []
    monkeypatch.setattr(
        cli, "_check_recovery_request",
        lambda api, request_id, receipt: checked.append((request_id, receipt)),
    )

    class FakeClient:
        def health(self):
            return {"status": "ok"}

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    cli._guest_then_dashboard()

    assert checked == [(17, "private-receipt")]




# Ensures public account creation offers only normal customer registration and a safe way back.
def test_guest_create_account_opens_customer_only_submenu(monkeypatch):
    """The public registration path cannot select or request an administrator role."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    choices = iter(["1", "0", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))

    class FakeClient:
        def health(self):
            return {"status": "ok"}

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    cli._guest_then_dashboard()

    rendered = output.getvalue()
    assert "Create a normal user account" in rendered
    assert "Back to welcome menu" in rendered
    assert "Create administrator account" not in rendered
    assert "Administrator registration" not in rendered


# Ensures the customer-only submenu routes to the existing registration API flow.
def test_guest_create_account_submenu_registers_normal_user(monkeypatch):
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    choices = iter([
        "1", "1", "demo_customer", "demo-password",
        "a-long-private-recovery-phrase", "a-long-private-recovery-phrase", "0",
    ])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))
    registrations = []

    class FakeClient:
        def health(self):
            return {"status": "ok"}

        def register(self, username, password, phrase):
            registrations.append((username, password, phrase))
            return {"id": 42, "username": username}

        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    cli._guest_then_dashboard()

    assert registrations == [(
        "demo_customer", "demo-password", "a-long-private-recovery-phrase"
    )]
    assert "Account created." in output.getvalue()

# Verifies an unverified user's dashboard does not unnecessarily redraw its home menu after every operation.
def test_unverified_dashboard_home_menu_is_rendered_once(monkeypatch):
    """Profile and asset discovery do not redraw the pending-verification menu."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    choices = iter(["1", "3", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))
    monkeypatch.setattr(cli, "clear_token", lambda: None)

    # Acts as a deterministic stand-in for NKChainClient so dashboard navigation can be tested without network calls or a running backend.
    class FakeClient:
        # Initializes the test double with the state needed by this dashboard scenario, avoiding a real HTTP client.
        def __init__(self, token=None):
            pass

        # Returns the test profile or next verification state expected by the dashboard scenario.
        def me(self):
            return {
                "id": 3,
                "username": "pending_customer",
                "role": "CUSTOMER",
                "is_verified": False,
                "is_admin": False,
            }

        # Returns the scenario's permission set so the test can verify role-appropriate menu options.
        def permissions(self):
            return {"permissions": ["profile:read"]}

        # Returns a controlled asset list for the asset-discovery menu path.
        def list_assets(self):
            return [{"symbol": "SMOKE"}]

        # Records or simulates a successful logout without making a network request.
        def logout(self):
            return None

        # Provides a no-op cleanup method matching the real client interface.
        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    monkeypatch.setattr(cli, "get_token", lambda: "test-token")

    assert cli._dashboard() is False

    rendered = output.getvalue()
    assert rendered.count("NKChain Customer Dashboard") == 1
    assert rendered.count("Account pending verification") == 1
    assert "pending_customer" in rendered
    assert "SMOKE" in rendered


# Verifies the dashboard refreshes its options when the backend reports that the user's verification state has changed.
def test_unverified_dashboard_rerenders_when_verification_changes(monkeypatch):
    """A refreshed verification change rebuilds the menu with new permissions."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    choices = iter(["2", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))
    monkeypatch.setattr(cli, "clear_token", lambda: None)

    # Acts as a deterministic stand-in for NKChainClient so dashboard navigation can be tested without network calls or a running backend.
    class FakeClient:
        # Initializes the test double with the state needed by this dashboard scenario, avoiding a real HTTP client.
        def __init__(self, token=None):
            self.me_calls = 0

        # Returns the test profile or next verification state expected by the dashboard scenario.
        def me(self):
            self.me_calls += 1
            return {
                "id": 3,
                "username": "pending_customer",
                "role": "CUSTOMER",
                "is_verified": self.me_calls > 1,
                "is_admin": False,
            }

        # Returns the scenario's permission set so the test can verify role-appropriate menu options.
        def permissions(self):
            return {"permissions": ["profile:read", "account:read"]}

        # Records or simulates a successful logout without making a network request.
        def logout(self):
            return None

        # Provides a no-op cleanup method matching the real client interface.
        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    monkeypatch.setattr(cli, "get_token", lambda: "test-token")

    assert cli._dashboard() is False

    rendered = output.getvalue()
    assert rendered.count("NKChain Customer Dashboard") == 2
    assert "Account pending verification" in rendered
    assert "Available operations" in rendered
    assert "Accounts" in rendered


@pytest.mark.parametrize(
    ("role", "is_admin"),
    [("CUSTOMER", False), ("ADMIN", True)],
)
# Verifies verified customer and administrator dashboards render their home menu once while exposing only permission-appropriate modules.
def test_verified_dashboard_home_menu_is_rendered_once(monkeypatch, role, is_admin):
    """Verified customer/admin home menus stay visible while actions run."""
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=110))
    # Asset registry, profile/security, then sign out.
    choices = iter(["4", "P", "0", "0"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(choices))
    monkeypatch.setattr(cli, "clear_token", lambda: None)

    # Acts as a deterministic stand-in for NKChainClient so dashboard navigation can be tested without network calls or a running backend.
    class FakeClient:
        # Initializes the test double with the state needed by this dashboard scenario, avoiding a real HTTP client.
        def __init__(self, token=None):
            pass

        # Returns the test profile or next verification state expected by the dashboard scenario.
        def me(self):
            return {
                "id": 2,
                "username": "verified_admin",
                "role": role,
                "is_verified": True,
                "is_admin": is_admin,
            }

        # Returns the scenario's permission set so the test can verify role-appropriate menu options.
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
                    "funding:create",
                ])
            return {"permissions": permissions}

        # Returns a controlled asset list for the asset-discovery menu path.
        def list_assets(self):
            return [{"symbol": "SMOKE"}]

        # Records or simulates a successful logout without making a network request.
        def logout(self):
            return None

        # Provides a no-op cleanup method matching the real client interface.
        def close(self):
            pass

    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    monkeypatch.setattr(cli, "get_token", lambda: "test-token")

    assert cli._dashboard() is False

    rendered = output.getvalue()
    assert rendered.count("NKChain Administrator Dashboard" if is_admin else "NKChain Customer Dashboard") == 1
    assert rendered.count("Available operations") == 1
    assert rendered.index("Accounts") < rendered.index("Transfers") < rendered.index("Balances") < rendered.index("Asset registry")
    if is_admin:
        assert "Asset administration" in rendered
        assert "User administration" in rendered
        assert "Administrative audit log" in rendered
        assert "System funding" in rendered
    else:
        assert "Asset administration" not in rendered
        assert "User administration" not in rendered
        assert "Administrative audit log" not in rendered
        assert "System funding" not in rendered



# Verifies transaction inspection displays individual ledger postings in a readable table.
def test_transaction_inspection_renders_ledger_postings(monkeypatch):
    from io import StringIO
    from rich.console import Console

    output = StringIO()
    monkeypatch.setattr(cli, "console", Console(file=output, width=120))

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



def test_pending_financial_operations_persist_per_user_and_type(monkeypatch):
    import client.session as session

    store = {}
    monkeypatch.setattr(
        session.keyring, "get_password",
        lambda service, username: store.get((service, username)),
    )
    monkeypatch.setattr(
        session.keyring, "set_password",
        lambda service, username, value: store.__setitem__((service, username), value),
    )
    monkeypatch.setattr(
        session.keyring, "delete_password",
        lambda service, username: store.pop((service, username)),
    )

    transfer = {
        "sender_account_id": 1,
        "receiver_account_id": 2,
        "asset": "USDC",
        "amount": "5.00",
        "reference": "transfer-stable-ref",
    }
    funding = {
        "account_id": 17,
        "asset": "USDC",
        "amount": "10.00",
        "reference": "funding-stable-ref",
    }

    session.save_pending_financial_operation(7, "transfer", transfer)
    session.save_pending_financial_operation(7, "funding", funding)
    session.save_pending_financial_operation(8, "transfer", {**transfer, "reference": "other-user-ref"})

    assert session.get_pending_financial_operation(7, "transfer") == transfer
    assert session.get_pending_financial_operation(7, "funding") == funding
    assert session.get_pending_financial_operation(8, "transfer")["reference"] == "other-user-ref"

    session.clear_pending_financial_operation(7, "transfer")
    assert session.get_pending_financial_operation(7, "transfer") is None
    assert session.get_pending_financial_operation(7, "funding") == funding
    assert session.get_pending_financial_operation(8, "transfer") is not None


def test_financial_operation_is_saved_before_request_and_retained_after_timeout(monkeypatch):
    saved = []
    cleared = []
    payload = {
        "sender_account_id": 1,
        "receiver_account_id": 2,
        "asset": "USDC",
        "amount": "5.00",
        "reference": "stable-transfer-ref",
    }

    monkeypatch.setattr(cli, "save_pending_financial_operation",
                        lambda user_id, kind, value: saved.append((user_id, kind, value)))
    monkeypatch.setattr(cli, "clear_pending_financial_operation",
                        lambda user_id, kind: cleared.append((user_id, kind)))

    class FakeClient:
        def transfer(self, sender, receiver, asset, amount, reference):
            assert saved == [(7, "transfer", payload)]
            raise cli.OutcomeUnknownError("The outcome is unknown.")

    cli._submit_financial_operation(FakeClient(), 7, "transfer", payload)

    assert saved == [(7, "transfer", payload)]
    assert cleared == []


def test_resumed_financial_operation_keeps_pending_after_auth_error(monkeypatch):
    saved = []
    cleared = []
    payload = {
        "sender_account_id": 1,
        "receiver_account_id": 2,
        "asset": "USDC",
        "amount": "5.00",
        "reference": "stable-transfer-ref",
    }

    monkeypatch.setattr(cli, "save_pending_financial_operation",
                        lambda user_id, kind, value: saved.append((user_id, kind, value)))
    monkeypatch.setattr(cli, "clear_pending_financial_operation",
                        lambda user_id, kind: cleared.append((user_id, kind)))

    class FakeClient:
        def transfer(self, sender, receiver, asset, amount, reference):
            raise cli.APIError("HTTP 401: session expired", status_code=401)

    cli._submit_financial_operation(FakeClient(), 7, "transfer", payload, resuming=True)

    assert saved == [(7, "transfer", payload)]
    assert cleared == []




# Verifies the interactive-only entry point rejects legacy direct-command arguments with the documented exit behavior.
def test_main_rejects_removed_direct_command_arguments(monkeypatch):
    """Legacy command syntax is rejected instead of silently ignored."""
    monkeypatch.setattr(cli.sys, "argv", ["nkchain", "accounts", "list"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
