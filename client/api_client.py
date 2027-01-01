# NKCHAIN FILE SUMMARY
# Purpose: Shared HTTPX adapter for every CLI workflow.
# Why this file matters: one adapter keeps endpoint paths, methods, payloads, auth headers, timeouts and error translation consistent across interactive workflows.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Shared HTTPX adapter for the interactive terminal client."""
from uuid import uuid4
from urllib.parse import quote
import httpx
from client.config import API_BASE_URL, REQUEST_TIMEOUT


class APIError(Exception):
    """A translated backend or transport error safe to show in the terminal."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class OutcomeUnknownError(APIError):
    """A financial write may have committed even though its response was lost."""


# Provides the CLI's single HTTP boundary to the FastAPI backend. It centralizes authentication headers, endpoint paths, timeouts and error translation so terminal workflows never access database models or services directly.
class NKChainClient:
    # Creates a reusable HTTPX client with the configured API URL and timeout, and optionally attaches a bearer token. Centralizing this setup keeps every CLI request consistent.
    def __init__(self, base_url: str = API_BASE_URL, token: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.http = httpx.Client(base_url=self.base_url, timeout=REQUEST_TIMEOUT)
        self.current_user: dict | None = None
        if token:
            self.http.headers["Authorization"] = f"Bearer {token}"

    # Closes the underlying HTTPX connection pool and releases sockets. Calling it when a workflow ends prevents leaked network resources.
    def close(self):
        self.http.close()

    # Sends an HTTP request, translates transport and backend failures into APIError, handles empty responses and parses JSON. This is the single place where HTTP behavior is normalized for all CLI operations.
    def request(self, method: str, path: str, **kwargs):
        financial_write = method.upper() == "POST" and (
            path in {"/transfers/", "/admin/funding"}
            or (path.startswith("/transfers/") and path.endswith("/reverse"))
        )
        operation = (
            "funding" if path == "/admin/funding"
            else "reversal" if path.startswith("/transfers/") and path.endswith("/reverse")
            else "transfer"
        )
        try:
            response = self.http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            if financial_write:
                raise OutcomeUnknownError(
                    f"The {operation} request timed out; its outcome is unknown. "
                    "check its original reference before retrying and reuse the exact same payload."
                ) from exc
            raise APIError("Request timed out. Try again when the service is available.") from exc
        except httpx.RequestError as exc:
            if financial_write:
                raise OutcomeUnknownError(
                    f"The {operation} request lost its connection; its outcome is unknown. "
                    "check its original reference before retrying and reuse the exact same payload."
                ) from exc
            raise APIError(f"Cannot reach NKChain API at {self.base_url}. Check the backend and API URL.") from exc
        if response.is_error:
            try:
                body = response.json()
                detail = body.get("detail", response.text) if isinstance(body, dict) else response.text
            except ValueError:
                detail = response.text
            if financial_write and response.status_code >= 500:
                raise OutcomeUnknownError(
                    f"The {operation} request returned HTTP {response.status_code}; "
                    "its outcome is unknown. Retry only with the original reference and exact same payload."
                )
            raise APIError(f"HTTP {response.status_code}: {detail}", status_code=response.status_code)
        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            if financial_write:
                raise OutcomeUnknownError(
                    f"The {operation} request returned an unreadable response; its outcome is unknown. "
                    "Retry only with the original reference and exact same payload."
                ) from exc
            raise APIError("The NKChain API returned invalid JSON.") from exc

    # Calls the API liveness endpoint so the guest flow can detect an unavailable backend before presenting workflows.
    def health(self):
        return self.request("GET", "/health")

    # Submits new user credentials to the public registration endpoint. The backend performs validation and password hashing; the CLI only transports the request.
    def register(self, username: str, password: str, reset_phrase: str):
        return self.request("POST", "/auth/register", json={"username": username, "password": password,
            "reset_phrase": reset_phrase, "reset_phrase_confirmation": reset_phrase})

    # Authenticates credentials, installs the returned bearer token on the HTTP client and caches the returned profile. This establishes the authenticated client session used by subsequent requests.
    def login(self, username: str, password: str):
        result = self.request("POST", "/auth/login", json={"username": username, "password": password})
        self.http.headers["Authorization"] = f"Bearer {result['access_token']}"
        self.current_user = result.get("user") or self.request("GET", "/auth/me")
        return result

    # Fetches the profile for the currently authenticated token and refreshes the local profile cache. The backend remains authoritative for the user's current role and verification state.
    def me(self):
        self.current_user = self.request("GET", "/auth/me")
        return self.current_user

    # Fetches the current permission set for the authenticated user. The CLI uses it to decide which menu options to display, while the API still enforces authorization.
    def permissions(self):
        return self.request("GET", "/auth/permissions")

    # Requests server-side token revocation and always clears the local Authorization header and profile cache. Local cleanup happens even if the network request fails.
    def logout(self):
        try:
            return self.request("POST", "/auth/logout")
        finally:
            self.http.headers.pop("Authorization", None)
            self.current_user = None

    # Requests the administrator user listing. Access is restricted by the backend's verified-administrator dependency.
    def list_users(self):
        return self.request("GET", "/users/")

    # Submits an administrator's requested verification-state change for a user. The backend owns authorization and audit recording.
    def verify_user(self, user_id: int, verified: bool):
        return self.request("PATCH", f"/users/{user_id}/verification", json={"is_verified": verified})

    # Allows an authenticated user to enroll or replace a recovery phrase after current-password verification.
    def update_recovery_phrase(self, current_password: str, phrase: str):
        return self.request("PUT", "/auth/recovery-phrase", json={"current_password": current_password,
            "reset_phrase": phrase, "reset_phrase_confirmation": phrase})

    # Submits a recovery phrase; the backend verifies it and returns a private receipt only when valid.
    def request_password_recovery(self, username: str, reset_phrase: str):
        return self.request("POST", "/auth/recovery-requests", json={"username": username, "reset_phrase": reset_phrase})

    # Polls a recovery request using its private receipt. An approved reset token is delivered once to this receipt holder.
    def recovery_status(self, request_id: int, receipt: str):
        return self.request("POST", f"/auth/recovery-requests/{request_id}/status", json={"receipt": receipt})

    # Changes the password using the one-time, five-minute reset token; the backend consumes it atomically.
    def complete_password_reset(self, reset_token: str, new_password: str, confirmation: str):
        return self.request("POST", "/auth/password-reset", json={"reset_token": reset_token,
            "new_password": new_password, "password_confirmation": confirmation})

    # Lists pending recovery requests for a verified administrator without returning any recovery secrets.
    def list_password_reset_requests(self):
        return self.request("GET", "/admin/password-reset-requests")

    # Approves or rejects a recovery request; the administrator never receives a reset phrase or password.
    def decide_password_reset(self, request_id: int, approved: bool):
        return self.request("POST", f"/admin/password-reset-requests/{request_id}/decision", json={"approved": approved})

    # Requests creation of an account for the authenticated principal. Ownership is derived by the backend, not supplied by the CLI.
    def create_account(self):
        return self.request("POST", "/accounts/", json={})

    # Retrieves one account by ID; the backend verifies that it belongs to the authenticated user before returning it.
    def get_account(self, account_id: int):
        return self.request("GET", f"/accounts/{account_id}")

    # Retrieves accounts belonging to the authenticated user. The endpoint avoids accepting a caller-selected owner ID.
    def list_user_accounts(self):
        return self.request("GET", "/accounts/")

    # Requests ledger-derived balances for an account. The API verifies ownership and calculates amounts from debit and credit postings.
    def balances(self, account_id: int):
        return self.request("GET", f"/accounts/{account_id}/balances")

    # Submits a transfer payload with a stable reference, generating one for internal callers when omitted. The reference enables safe retry handling by the backend.
    def transfer(self, sender_account_id: int, receiver_account_id: int, asset: str,
                 amount: str, reference: str | None = None):
        return self.request("POST", "/transfers/", json={
            "sender_account_id": sender_account_id, "receiver_account_id": receiver_account_id,
            "asset": asset, "amount": amount, "reference": reference or str(uuid4()),
        })

    # Retrieves the authenticated user's transaction history with a bounded limit. Participant visibility is enforced by the API.
    def list_transactions(self, limit: int = 100):
        return self.request("GET", "/transfers/", params={"limit": limit})

    # Retrieves a participant-visible transaction and its exact ledger postings. It lets the CLI show the accounting evidence behind a transaction.
    def get_transfer(self, reference: str):
        """Retrieve a participant-visible transaction and its exact ledger postings."""
        return self.request("GET", f"/transfers/{quote(reference, safe='')}")

    # Retrieves registered asset metadata for discovery and selection in the CLI.
    def list_assets(self):
        return self.request("GET", "/assets/")

    # Retrieves the registry record for one asset symbol, including its active status and precision.
    def get_asset(self, symbol: str):
        return self.request("GET", f"/assets/{symbol}")

    # Submits new asset metadata to the administrator-only registry endpoint. Validation and audit logging are performed by the backend.
    def register_asset(self, symbol: str, name: str, decimal_places: int):
        return self.request("POST", "/assets/", json={
            "symbol": symbol, "name": name, "decimal_places": decimal_places,
        })

    # Calls the activation or deactivation endpoint based on the requested state. A single client method keeps the UI independent of route-specific details.
    def set_asset_active(self, symbol: str, is_active: bool):
        action = "activate" if is_active else "deactivate"
        return self.request("PATCH", f"/assets/{symbol}/{action}")

    # Requests an administrator-authorized compensating transaction using the original transaction ID and a unique reversal reference. The backend preserves the original postings and records the reversal.
    def reverse_transaction(self, transaction_id: int, reference: str):
        return self.request("POST", f"/transfers/{transaction_id}/reverse", json={"reference": reference})

    # Lists USER accounts and usernames visible to a verified administrator so the funding menu can identify a target without relying on guessed account IDs.
    def list_fundable_accounts(self):
        return self.request("GET", "/admin/accounts")

    # Requests a system-funded credit to a customer account. The API requires a verified administrator and records the financial event and audit attribution atomically.
    def fund_user_account(self, account_id: int, asset: str, amount: str, reference: str):
        return self.request("POST", "/admin/funding", json={
            "account_id": account_id, "asset": asset, "amount": amount, "reference": reference,
        })

    # Retrieves a bounded set of administrative audit events. The backend verifies administrator access before exposing operational history.
    def audit_logs(self, limit: int = 100):
        return self.request("GET", "/admin/audit-logs", params={"limit": limit})
