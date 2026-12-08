
"""
This module provides the HTTP client used by the NKChain
terminal application.

It centralises API communication, request handling and
error translation so the rest of the client does not need
to manage HTTP responses directly.
"""

import httpx

from client.config import API_BASE_URL, REQUEST_TIMEOUT


class APIError(Exception):
    """Represents an error returned by or encountered while calling the API."""
    pass


class NKChainClient:
    """
    Handles communication with the NKChain backend.

    A single HTTP client is reused throughout the terminal
    session to avoid repeatedly creating connections.
    """

    def __init__(self, base_url: str = API_BASE_URL):
        self.base_url = base_url.rstrip("/")

        self.http = httpx.Client(
            base_url=self.base_url,
            timeout=REQUEST_TIMEOUT,
        )

    def close(self):
        """Closes the underlying HTTP client."""
        self.http.close()

    def request(self, method: str, path: str, **kwargs):
        """
        Sends an HTTP request to the NKChain API.

        Network errors and unsuccessful HTTP responses are
        converted into APIError so the terminal interface
        can display them consistently.
        """
        try:
            response = self.http.request(method, path, **kwargs)

        except httpx.RequestError as exc:
            raise APIError(
                f"Cannot reach NKChain API at {self.base_url}. "
                "Check that the backend is running and the URL is correct."
            ) from exc

        if response.is_error:
            try:
                error_data = response.json()

                if isinstance(error_data, dict):
                    detail = error_data.get("detail", response.text)
                else:
                    detail = response.text

            except ValueError:
                detail = response.text

            raise APIError(
                f"HTTP {response.status_code}: {detail}"
            )

        # Some successful endpoints return no response body.
        if response.status_code == 204 or not response.content:
            return None

        try:
            return response.json()

        except ValueError as exc:
            raise APIError(
                "The NKChain API returned an invalid JSON response."
            ) from exc

    def health(self):
        """Checks whether the backend is responding."""
        return self.request("GET", "/health")

    # ---------------------------------------------------------
    # User operations
    # ---------------------------------------------------------

    def create_user(self, username: str):
        """Creates a new NKChain user."""
        return self.request(
            "POST",
            "/users/",
            json={"username": username},
        )

    def list_users(self):
        """Retrieves registered users."""
        return self.request("GET", "/users/")

    # ---------------------------------------------------------
    # Account operations
    # ---------------------------------------------------------

    def create_account(self, user_id: int):
        """
        Creates a USER account belonging to an existing user.

        Assets are not attached to accounts. An account can
        hold balances in multiple registered assets.
        """
        return self.request(
            "POST",
            "/accounts/",
            json={"user_id": user_id},
        )

    def get_account(self, account_id: int):
        """Retrieves an account by its ID."""
        return self.request(
            "GET",
            f"/accounts/{account_id}",
        )

    def list_user_accounts(self, user_id: int):
        """Retrieves all USER accounts belonging to a user."""
        return self.request(
            "GET",
            f"/accounts/user/{user_id}",
        )

    # ---------------------------------------------------------
    # Transfer operations
    # ---------------------------------------------------------

    def transfer(
        self,
        sender_account_id: int,
        receiver_account_id: int,
        asset: str,
        amount: str,
        reference: str | None = None,
    ):
        """
        Submits an account-to-account transfer.

        The amount is sent as a decimal string to preserve
        financial precision.

        A caller-supplied reference can be used to identify
        a transfer request. The backend enforces uniqueness.
        """
        payload = {
            "sender_account_id": sender_account_id,
            "receiver_account_id": receiver_account_id,
            "asset": asset,
            "amount": amount,
            "reference": reference or None,
        }

        return self.request(
            "POST",
            "/transfers/",
            json=payload,
        )

    def list_transactions(self, limit: int = 100):
        """Retrieves recent ledger transactions."""
        return self.request(
            "GET",
            "/transfers/",
            params={"limit": limit},
        )
