"""Authenticated HTTP client for the NKChain terminal application."""

from uuid import uuid4

import httpx

from client.config import API_BASE_URL, REQUEST_TIMEOUT


class APIError(Exception):
    """Represents an API or network failure."""


class NKChainClient:
    """Owns one HTTP connection pool and one authenticated CLI session."""

    def __init__(self, base_url: str = API_BASE_URL):
        self.base_url = base_url.rstrip("/")
        self.http = httpx.Client(base_url=self.base_url, timeout=REQUEST_TIMEOUT)
        self.current_user: dict | None = None

    def close(self):
        self.http.close()

    def request(self, method: str, path: str, **kwargs):
        try:
            response = self.http.request(method, path, **kwargs)
        except httpx.RequestError as exc:
            raise APIError(
                f"Cannot reach NKChain API at {self.base_url}. "
                "Check that the backend is running and the URL is correct."
            ) from exc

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
        return self.request(
            "POST", "/users/", json={"username": username, "password": password}
        )

    def login(self, username: str, password: str):
        result = self.request(
            "POST", "/auth/token", json={"username": username, "password": password}
        )
        self.http.headers["Authorization"] = f"Bearer {result['access_token']}"
        self.current_user = self.request("GET", "/auth/me")
        return self.current_user

    def logout(self):
        self.http.headers.pop("Authorization", None)
        self.current_user = None

    def list_users(self):
        return self.request("GET", "/users/")

    def create_account(self):
        if self.current_user is None:
            raise APIError("Log in before creating an account.")
        return self.request(
            "POST", "/accounts/", json={"user_id": self.current_user["id"]}
        )

    def get_account(self, account_id: int):
        return self.request("GET", f"/accounts/{account_id}")

    def list_user_accounts(self):
        if self.current_user is None:
            raise APIError("Log in before viewing accounts.")
        return self.request("GET", f"/accounts/user/{self.current_user['id']}")

    def transfer(
        self,
        sender_account_id: int,
        receiver_account_id: int,
        asset: str,
        amount: str,
        reference: str | None = None,
    ):
        # Generate the key before sending so the same key can be reused if
        # the caller retries this exact operation after a lost response.
        idempotency_key = reference or str(uuid4())
        return self.request(
            "POST",
            "/transfers/",
            json={
                "sender_account_id": sender_account_id,
                "receiver_account_id": receiver_account_id,
                "asset": asset,
                "amount": amount,
                "reference": idempotency_key,
            },
        )

    def list_transactions(self, limit: int = 100):
        return self.request("GET", "/transfers/", params={"limit": limit})

    def list_assets(self):
        return self.request("GET", "/assets/")

    def register_asset(self, symbol: str, name: str, decimal_places: int):
        return self.request(
            "POST",
            "/assets/",
            json={
                "symbol": symbol,
                "name": name,
                "decimal_places": decimal_places,
            },
        )

    def set_asset_active(self, symbol: str, is_active: bool):
        return self.request(
            "PATCH",
            f"/assets/{symbol}/status",
            json={"is_active": is_active},
        )

    def reverse_transaction(self, transaction_id: int, reference: str):
        return self.request(
            "POST",
            f"/transfers/{transaction_id}/reverse",
            json={"reference": reference},
        )
