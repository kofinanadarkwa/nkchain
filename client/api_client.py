# NKCHAIN FILE SUMMARY
# Purpose: Shared HTTPX adapter for every CLI workflow.
# Why this file matters: one adapter keeps endpoint paths, methods, payloads, auth headers, timeouts and error translation consistent across interactive and automation modes.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Shared HTTPX adapter for the interactive and direct-command CLI."""
from uuid import uuid4
import httpx
from client.config import API_BASE_URL, REQUEST_TIMEOUT


class APIError(Exception):
    """A translated backend or transport error safe to show in the terminal."""


class NKChainClient:
    def __init__(self, base_url: str = API_BASE_URL, token: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.http = httpx.Client(base_url=self.base_url, timeout=REQUEST_TIMEOUT)
        self.current_user: dict | None = None
        if token:
            self.http.headers["Authorization"] = f"Bearer {token}"

    def close(self):
        self.http.close()

    def request(self, method: str, path: str, **kwargs):
        try:
            response = self.http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise APIError("Request timed out. For a transfer, check its original reference before retrying.") from exc
        except httpx.RequestError as exc:
            raise APIError(f"Cannot reach NKChain API at {self.base_url}. Check the backend and API URL.") from exc
        if response.is_error:
            try:
                body = response.json()
                detail = body.get("detail", response.text) if isinstance(body, dict) else response.text
            except ValueError:
                detail = response.text
            raise APIError(f"HTTP {response.status_code}: {detail}")
        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise APIError("The NKChain API returned invalid JSON.") from exc

    def health(self):
        return self.request("GET", "/health")

    def register(self, username: str, password: str):
        return self.request("POST", "/auth/register", json={"username": username, "password": password})

    def login(self, username: str, password: str):
        result = self.request("POST", "/auth/login", json={"username": username, "password": password})
        self.http.headers["Authorization"] = f"Bearer {result['access_token']}"
        self.current_user = result.get("user") or self.request("GET", "/auth/me")
        return result

    def me(self):
        self.current_user = self.request("GET", "/auth/me")
        return self.current_user

    def permissions(self):
        return self.request("GET", "/auth/permissions")

    def logout(self):
        try:
            return self.request("POST", "/auth/logout")
        finally:
            self.http.headers.pop("Authorization", None)
            self.current_user = None

    def list_users(self):
        return self.request("GET", "/users/")

    def verify_user(self, user_id: int, verified: bool):
        return self.request("PATCH", f"/users/{user_id}/verification", json={"is_verified": verified})

    def set_user_password(self, user_id: int, password: str):
        return self.request("PATCH", f"/users/{user_id}/password", json={"password": password})

    def create_account(self):
        return self.request("POST", "/accounts/", json={})

    def get_account(self, account_id: int):
        return self.request("GET", f"/accounts/{account_id}")

    def list_user_accounts(self):
        return self.request("GET", "/accounts/")

    def balances(self, account_id: int):
        return self.request("GET", f"/accounts/{account_id}/balances")

    def transfer(self, sender_account_id: int, receiver_account_id: int, asset: str,
                 amount: str, reference: str | None = None):
        return self.request("POST", "/transfers/", json={
            "sender_account_id": sender_account_id, "receiver_account_id": receiver_account_id,
            "asset": asset, "amount": amount, "reference": reference or str(uuid4()),
        })

    def list_transactions(self, limit: int = 100):
        return self.request("GET", "/transfers/", params={"limit": limit})

    def get_transfer(self, reference: str):
        """Retrieve a participant-visible transaction and its exact ledger postings."""
        return self.request("GET", f"/transfers/{reference}")

    def list_assets(self):
        return self.request("GET", "/assets/")

    def get_asset(self, symbol: str):
        return self.request("GET", f"/assets/{symbol}")

    def register_asset(self, symbol: str, name: str, decimal_places: int):
        return self.request("POST", "/assets/", json={
            "symbol": symbol, "name": name, "decimal_places": decimal_places,
        })

    def set_asset_active(self, symbol: str, is_active: bool):
        action = "activate" if is_active else "deactivate"
        return self.request("PATCH", f"/assets/{symbol}/{action}")

    def reverse_transaction(self, transaction_id: int, reference: str):
        return self.request("POST", f"/transfers/{transaction_id}/reverse", json={"reference": reference})

    def audit_logs(self, limit: int = 100):
        return self.request("GET", "/admin/audit-logs", params={"limit": limit})
