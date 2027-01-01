# NKCHAIN FILE SUMMARY
# Purpose: HTTPX client contract tests.
# Why this file matters: locks down HTTP methods, paths, payloads, query parameters, authentication propagation and error handling independently of CLI presentation.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""HTTP contract tests for every public NKChainClient operation.

MockTransport keeps these tests independent of a running API/database while
asserting the exact wire contract the CLI relies on.
"""
import json

import httpx
import pytest

from client.api_client import APIError, NKChainClient, OutcomeUnknownError


@pytest.fixture
# Builds an NKChainClient against an in-memory HTTPX mock transport, allowing endpoint behavior to be tested without a live API.
def client_factory():
    clients = []

    # Creates a client with a supplied mock request handler and optional token, providing deterministic HTTP responses for contract tests.
    def build(handler, token="test-token"):
        client = NKChainClient(base_url="https://nkchain.test", token=token)
        client.http.close()
        client.http = httpx.Client(
            base_url=client.base_url,
            timeout=10,
            transport=httpx.MockTransport(handler),
            headers={"Authorization": f"Bearer {token}"} if token else {},
        )
        clients.append(client)
        return client

    yield build
    for client in clients:
        client.close()


@pytest.mark.parametrize(
    ("operation", "method", "path", "kwargs"),
    [
        ("health", "GET", "/health", {}),
        ("register", "POST", "/auth/register",
         {"json": {"username": "alice", "password": "long-password", "reset_phrase": "a-long-private-recovery-phrase", "reset_phrase_confirmation": "a-long-private-recovery-phrase"}}),
        ("login", "POST", "/auth/login",
         {"json": {"username": "alice", "password": "long-password"}}),
        ("me", "GET", "/auth/me", {}),
        ("permissions", "GET", "/auth/permissions", {}),
        ("logout", "POST", "/auth/logout", {}),
        ("list_users", "GET", "/users/", {}),
        ("verify_user", "PATCH", "/users/17/verification",
         {"json": {"is_verified": False}}),
        ("create_account", "POST", "/accounts/", {"json": {}}),
        ("get_account", "GET", "/accounts/17", {}),
        ("list_user_accounts", "GET", "/accounts/", {}),
        ("balances", "GET", "/accounts/17/balances", {}),
        ("transfer", "POST", "/transfers/",
         {"json": {"sender_account_id": 1, "receiver_account_id": 2,
                   "asset": "USDC", "amount": "12.50", "reference": "ref-123"}}),
        ("list_transactions", "GET", "/transfers/", {"params": {"limit": 25}}),
        ("get_transfer", "GET", "/transfers/ref-123", {}),
        ("list_assets", "GET", "/assets/", {}),
        ("get_asset", "GET", "/assets/USDC", {}),
        ("register_asset", "POST", "/assets/",
         {"json": {"symbol": "USDC", "name": "USD Coin", "decimal_places": 6}}),
        ("set_asset_active", "PATCH", "/assets/USDC/activate", {}),
        ("reverse_transaction", "POST", "/transfers/91/reverse",
         {"json": {"reference": "reversal-91"}}),
        ("list_fundable_accounts", "GET", "/admin/accounts", {}),
        ("fund_user_account", "POST", "/admin/funding",
         {"json": {"account_id": 17, "asset": "USDC", "amount": "25.00", "reference": "fund-17"}}),
        ("request_password_recovery", "POST", "/auth/recovery-requests", {"json": {"username": "alice", "reset_phrase": "a-long-private-recovery-phrase"}}),
        ("recovery_status", "POST", "/auth/recovery-requests/17/status", {"json": {"receipt": "x" * 40}}),
        ("complete_password_reset", "POST", "/auth/password-reset", {"json": {"reset_token": "x" * 48, "new_password": "new-password-123", "password_confirmation": "new-password-123"}}),
        ("list_password_reset_requests", "GET", "/admin/password-reset-requests", {}),
        ("decide_password_reset", "POST", "/admin/password-reset-requests/17/decision", {"json": {"approved": True}}),
        ("audit_logs", "GET", "/admin/audit-logs", {"params": {"limit": 40}}),
    ],
)
# Checks every client operation uses the expected HTTP method, path, payload and query parameters. This prevents CLI/backend contract drift.
def test_every_client_method_uses_expected_http_contract(
    client_factory, operation, method, path, kwargs
):
    captured = []

    # Returns controlled responses while recording requests so the test can inspect the outgoing contract.
    def handler(request):
        captured.append(request)
        payload = {"access_token": "rotated-token", "user": {"id": 1}}
        if operation == "logout":
            return httpx.Response(204)
        return httpx.Response(200, json=payload)

    api = client_factory(handler)
    calls = {
        "health": lambda: api.health(),
        "register": lambda: api.register("alice", "long-password", "a-long-private-recovery-phrase"),
        "login": lambda: api.login("alice", "long-password"),
        "me": lambda: api.me(),
        "permissions": lambda: api.permissions(),
        "logout": lambda: api.logout(),
        "update_recovery_phrase": lambda: api.update_recovery_phrase("current-password-123", "a-long-private-recovery-phrase"),
        "list_users": lambda: api.list_users(),
        "verify_user": lambda: api.verify_user(17, False),
        "create_account": lambda: api.create_account(),
        "get_account": lambda: api.get_account(17),
        "list_user_accounts": lambda: api.list_user_accounts(),
        "balances": lambda: api.balances(17),
        "transfer": lambda: api.transfer(1, 2, "USDC", "12.50", "ref-123"),
        "list_transactions": lambda: api.list_transactions(25),
        "get_transfer": lambda: api.get_transfer("ref-123"),
        "list_assets": lambda: api.list_assets(),
        "get_asset": lambda: api.get_asset("USDC"),
        "register_asset": lambda: api.register_asset("USDC", "USD Coin", 6),
        "set_asset_active": lambda: api.set_asset_active("USDC", True),
        "reverse_transaction": lambda: api.reverse_transaction(91, "reversal-91"),
        "list_fundable_accounts": lambda: api.list_fundable_accounts(),
        "fund_user_account": lambda: api.fund_user_account(17, "USDC", "25.00", "fund-17"),
        "request_password_recovery": lambda: api.request_password_recovery("alice", "a-long-private-recovery-phrase"),
        "recovery_status": lambda: api.recovery_status(17, "x" * 40),
        "complete_password_reset": lambda: api.complete_password_reset("x" * 48, "new-password-123", "new-password-123"),
        "list_password_reset_requests": lambda: api.list_password_reset_requests(),
        "decide_password_reset": lambda: api.decide_password_reset(17, True),
        "audit_logs": lambda: api.audit_logs(40),
    }
    calls[operation]()

    assert len(captured) == 1
    request = captured[0]
    assert request.method == method
    assert request.url.path == path
    assert dict(request.url.params) == {key: str(value) for key, value in kwargs.get("params", {}).items()}
    if "json" in kwargs:
        assert request.read()
        assert json.loads(request.content) == kwargs["json"]
    assert request.headers["Authorization"] == "Bearer test-token"


# Verifies a successful login attaches the issued bearer token to subsequent API calls.
def test_login_propagates_new_bearer_token_to_follow_up_requests(client_factory):
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path == "/auth/login":
            return httpx.Response(200, json={
                "access_token": "fresh-token",
                "user": {"id": 3, "username": "alice"},
            })
        return httpx.Response(200, json={"id": 3, "username": "alice"})

    api = client_factory(handler, token=None)
    api.login("alice", "long-password")
    api.me()

    assert "Authorization" not in seen[0].headers
    assert seen[1].headers["Authorization"] == "Bearer fresh-token"


@pytest.mark.parametrize("status_code", [401, 403, 404, 409])
# Verifies non-success HTTP responses become a consistent APIError with useful backend details.
def test_http_error_statuses_are_translated_to_api_error(client_factory, status_code):
    def handler(request):
        return httpx.Response(status_code, json={"detail": "contract failure"})

    api = client_factory(handler)
    with pytest.raises(APIError, match=f"HTTP {status_code}: contract failure"):
        api.health()


# Verifies connection failures produce a terminal-safe message that helps the operator diagnose an unavailable backend.
def test_api_unavailable_is_reported_as_actionable_api_error(client_factory):
    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    api = client_factory(handler)
    with pytest.raises(APIError, match="Cannot reach NKChain API"):
        api.health()


# Verifies timeouts warn users to check the original transfer reference instead of blindly submitting a second financial operation.
def test_timeout_is_reported_without_suggesting_blind_transfer_retry(client_factory):
    def handler(request):
        raise httpx.ReadTimeout("timed out", request=request)

    api = client_factory(handler)
    with pytest.raises(APIError, match="check its original reference before retrying"):
        api.transfer(1, 2, "USDC", "1.00", "stable-reference")



@pytest.mark.parametrize(
    ("operation", "invoke"),
    [
        ("transfer", lambda api: api.transfer(1, 2, "USDC", "1.00", "stable-transfer-ref")),
        ("funding", lambda api: api.fund_user_account(17, "USDC", "1.00", "stable-funding-ref")),
        ("reversal", lambda api: api.reverse_transaction(91, "stable-reversal-ref")),
    ],
)
def test_financial_request_timeout_is_marked_as_outcome_unknown(client_factory, operation, invoke):
    def handler(request):
        raise httpx.ReadTimeout("timed out", request=request)

    api = client_factory(handler)
    with pytest.raises(OutcomeUnknownError, match="outcome is unknown"):
        invoke(api)


# Checks the client's endpoint paths exist in the backend OpenAPI contract, catching mismatched routes.
def test_client_endpoints_are_present_in_backend_openapi():
    """Catch client/backend route drift even when mocked HTTP calls still pass."""
    from app.main import app as backend_app

    operations = {
        ("GET", "/health"),
        ("POST", "/auth/register"),
        ("POST", "/auth/login"),
        ("GET", "/auth/me"),
        ("GET", "/auth/permissions"),
        ("POST", "/auth/logout"),
        ("PUT", "/auth/recovery-phrase"),
        ("GET", "/users/"),
        ("PATCH", "/users/{user_id}/verification"),
        ("POST", "/accounts/"),
        ("GET", "/accounts/{account_id}"),
        ("GET", "/accounts/"),
        ("GET", "/accounts/{account_id}/balances"),
        ("POST", "/transfers/"),
        ("GET", "/transfers/"),
        ("GET", "/transfers/{reference}"),
        ("GET", "/assets/"),
        ("GET", "/assets/{symbol}"),
        ("POST", "/assets/"),
        ("PATCH", "/assets/{symbol}/activate"),
        ("PATCH", "/assets/{symbol}/deactivate"),
        ("POST", "/transfers/{transaction_id}/reverse"),
        ("GET", "/admin/accounts"),
        ("POST", "/admin/funding"),
        ("POST", "/auth/recovery-requests"),
        ("POST", "/auth/recovery-requests/{request_id}/status"),
        ("POST", "/auth/password-reset"),
        ("GET", "/admin/password-reset-requests"),
        ("POST", "/admin/password-reset-requests/{request_id}/decision"),
        ("GET", "/admin/audit-logs"),
    }
    paths = backend_app.openapi()["paths"]

    missing = sorted(
        f"{method} {path}"
        for method, path in operations
        if path not in paths or method.lower() not in paths[path]
    )

    assert not missing, "Client calls have no matching backend route: " + ", ".join(missing)



@pytest.mark.parametrize(
    ("active", "expected_path"),
    [(True, "/assets/USDC/activate"), (False, "/assets/USDC/deactivate")],
)
# Verifies activation and deactivation requests map to the corresponding backend routes.
def test_set_asset_active_selects_the_matching_backend_route(
    client_factory, active, expected_path
):
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json={"symbol": "USDC", "is_active": active})

    api = client_factory(handler)
    api.set_asset_active("USDC", active)

    assert len(captured) == 1
    assert captured[0].method == "PATCH"
    assert captured[0].url.path == expected_path
