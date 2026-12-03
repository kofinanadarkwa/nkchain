import httpx

from client.config import API_BASE_URL, REQUEST_TIMEOUT


class APIError(Exception):
    pass


class NKChainClient:
    def __init__(self, base_url: str = API_BASE_URL):
        self.base_url = base_url.rstrip("/")
        self.http = httpx.Client(base_url = self.base_url, timeout = REQUEST_TIMEOUT)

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
                detail = response.json().get("detail", response.text)

            except ValueError:
                detail = response.text
                
            raise APIError(f"HTTP {response.status_code}: {detail}")

        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def health(self):
        return self.request("GET", "/health")

    def create_user(self, username):
        return self.request("POST", "/users/", json={"username": username})

    def list_users(self):
        return self.request("GET", "/users/")

    def create_wallet(self, user_id, asset):
        return self.request("POST", "/wallets/", json={"user_id": user_id, "asset": asset})

    def list_wallets(self):
        return self.request("GET", "/wallets/")

    def get_wallet(self, wallet_id):
        return self.request("GET", f"/wallets/{wallet_id}")

    def get_balance(self, wallet_id):
        return self.request("GET", f"/wallets/{wallet_id}/balance")

    def fund_wallet(self, wallet_id, amount, reference):
        return self.request(
            "POST", f"/wallets/{wallet_id}/fund",
            json = {"amount": amount, "reference": reference}
        )

    def transfer(self, sender_id, receiver_id, asset, amount, reference = None):
        payload = {
            "sender_wallet_id": sender_id,
            "receiver_wallet_id": receiver_id,
            "asset": asset,
            "amount": amount,
            "reference": reference or None,
        }
        return self.request("POST", "/transfers/", json = payload)

    def list_transactions(self, limit = 100):
        return self.request("GET", "/transfers/", params = {"limit": limit})

    def list_ledger_entries(self, wallet_id = None, transaction_id = None, limit = 200):
        params = {"limit": limit}

        if wallet_id is not None:
            params["wallet_id"] = wallet_id

        if transaction_id is not None:
            params["transaction_id"] = transaction_id

        return self.request("GET", "/ledger/entries", params = params)
