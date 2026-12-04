
import httpx
# Imports HTTPX, a Python HTTP client library.
# It allows this application to communicate with NKChain's
# backend API through HTTP requests.


from client.config import API_BASE_URL, REQUEST_TIMEOUT
# Imports two configuration values:
# API_BASE_URL: The base address of the NKChain backend.
# REQUEST_TIMEOUT: The maximum time to wait for a response
# before the request times out.


class APIError(Exception):
    # Defines a custom exception for errors encountered
    # while communicating with the NKChain API.
    #
    # This allows the client to distinguish API communication
    # errors from ordinary Python exceptions.
    pass


class NKChainClient:
    # Defines the client responsible for communicating
    # with the NKChain backend.

    def __init__(self, base_url: str = API_BASE_URL):
        # Constructor: runs when an NKChainClient object is created.
        #
        # base_url is the address of the backend API.
        # If no address is provided, API_BASE_URL is used.

        self.base_url = base_url.rstrip("/")
        # Removes trailing forward slashes from the URL.
        #
        # Example:
        # "http://localhost:8000/" becomes
        # "http://localhost:8000"
        #
        # This prevents accidental double slashes when
        # constructing API endpoint paths.

        self.http = httpx.Client(
            base_url=self.base_url,
            timeout=REQUEST_TIMEOUT
        )
        # Creates a reusable HTTP client.
        #
        # Instead of creating a new HTTP connection for every
        # request, HTTPX can reuse connections through connection
        # pooling.
        #
        # base_url is automatically prefixed to relative paths.
        # timeout determines how long requests can wait.


    def close(self):
        # Closes the HTTP client and releases its resources.
        #
        # This is important because HTTP clients can maintain
        # open network connections.
        self.http.close()


    def request(self, method: str, path: str, **kwargs):
        # Defines a central method for sending HTTP requests.
        #
        # method: HTTP method, e.g. GET, POST, PUT or DELETE.
        # path: API endpoint being accessed.
        # **kwargs: Additional arguments passed to HTTPX,
        # such as JSON payloads and query parameters.

        try:
            response = self.http.request(method, path, **kwargs)
            # Sends the HTTP request to the backend.
            #
            # Example:
            # self.request("GET", "/users/")
            #
            # HTTPX combines the base URL and endpoint path,
            # sends the request and returns an HTTP response.

        except httpx.RequestError as exc:
            # Catches network-level errors.
            #
            # Examples include:
            # - Backend server unavailable.
            # - Connection failures.
            # - Request timeouts.
            #
            # These errors occur when the client cannot
            # successfully complete the HTTP request.

            raise APIError(
                f"Cannot reach NKChain API at {self.base_url}. "
                "Check that the backend is running and the URL is correct."
            ) from exc
            # Raises our custom APIError instead of exposing
            # the raw HTTPX exception to the rest of the client.
            #
            # "from exc" preserves the original exception
            # as the cause, which helps with debugging.


        if response.is_error:
            # Checks whether the HTTP response has a 4xx or 5xx
            # status code.
            #
            # Examples:
            # 400: Bad Request
            # 404: Not Found
            # 422: Unprocessable Entity
            # 500: Internal Server Error

            try:
                detail = response.json().get("detail", response.text)
                # Attempts to parse the response body as JSON.
                #
                # FastAPI commonly returns errors in this format:
                # {"detail": "Insufficient balance"}
                #
                # .get("detail", response.text) extracts the
                # detail field if it exists.
                #
                # Otherwise, it uses the raw response text.

            except ValueError:
                detail = response.text
                # If the response body is not valid JSON,
                # use the raw response text instead.

            raise APIError(f"HTTP {response.status_code}: {detail}")
            # Raises a custom exception containing the HTTP
            # status code and the error returned by the backend.


        if response.status_code == 204 or not response.content:
            # Checks whether the backend returned HTTP 204
            # (No Content), or whether the response body is empty.
            #
            # In either case, there is no JSON response to decode.
            return None

        return response.json()
        # Converts the JSON response body into a Python object.
        #
        # JSON objects become Python dictionaries.
        # JSON arrays become Python lists.
        # JSON strings, numbers and booleans become their
        # corresponding Python values.


    def health(self):
        # Checks whether the NKChain backend is responding.
        return self.request("GET", "/health")
        # Sends a GET request to the /health endpoint.


    def create_user(self, username):
        # Creates a new user in NKChain.
        return self.request(
            "POST",
            "/users/",
            json={"username": username}
        )
        # Sends the username as a JSON request body.
        # POST is used because a new resource is being created.


    def list_users(self):
        # Retrieves the list of users from NKChain.
        return self.request("GET", "/users/")


    def create_wallet(self, user_id, asset):
        # Creates a wallet belonging to a particular user.
        return self.request(
            "POST",
            "/wallets/",
            json={"user_id": user_id, "asset": asset}
        )
        # Sends the user ID and asset as JSON.
        # For example, the asset could be USDT or USDC.


    def list_wallets(self):
        # Retrieves all wallets exposed by the backend API.
        return self.request("GET", "/wallets/")


    def get_wallet(self, wallet_id):
        # Retrieves a particular wallet using its ID.
        return self.request("GET", f"/wallets/{wallet_id}")


    def get_balance(self, wallet_id):
        # Retrieves the balance associated with a wallet.
        return self.request(
            "GET",
            f"/wallets/{wallet_id}/balance"
        )


    def fund_wallet(self, wallet_id, amount, reference):
        # Requests that a wallet be funded with a specified amount.
        #
        # wallet_id: The wallet being funded.
        # amount: The amount being credited.
        # reference: A unique reference identifying the funding operation.

        return self.request(
            "POST",
            f"/wallets/{wallet_id}/fund",
            json={"amount": amount, "reference": reference}
        )
        # Sends the funding information to the backend.
        # The backend is responsible for validating the request,
        # applying business rules and recording the ledger entries.


    def transfer(
        self,
        sender_id,
        receiver_id,
        asset,
        amount,
        reference=None
    ):
        # Requests a transfer between two wallets.
        #
        # sender_id: ID of the wallet sending the funds.
        # receiver_id: ID of the wallet receiving the funds.
        # asset: Currency being transferred.
        # amount: Amount being transferred.
        # reference: Optional transaction reference.

        payload = {
            "sender_wallet_id": sender_id,
            "receiver_wallet_id": receiver_id,
            "asset": asset,
            "amount": amount,
            "reference": reference or None,
        }
        # Constructs the JSON payload that will be sent to
        # the NKChain transfer endpoint.
        #
        # reference or None means that a falsy reference
        # (such as an empty string) is converted to None.

        return self.request(
            "POST",
            "/transfers/",
            json=payload
        )
        # Sends the transfer request to the backend.
        #
        # IMPORTANT:
        # The client does not directly debit or credit wallets.
        # The backend's transfer service is responsible for
        # executing the actual financial operation.


    def list_transactions(self, limit=100):
        # Retrieves transaction records.
        #
        # limit controls the maximum number of records requested.
        #
        # Query parameters are appended to the URL.
        # Example: /transfers/?limit=100

        return self.request(
            "GET",
            "/transfers/",
            params={"limit": limit}
        )


    def list_ledger_entries(
        self,
        wallet_id=None,
        transaction_id=None,
        limit=200
    ):
        # Retrieves ledger entries, optionally filtered by wallet
        # or transaction ID.
        #
        # wallet_id: Only return entries associated with this wallet.
        # transaction_id: Only return entries associated with
        # this transaction.
        # limit: Maximum number of entries requested.

        params = {"limit": limit}
        # Starts with the limit query parameter.

        if wallet_id is not None:
            params["wallet_id"] = wallet_id
            # Adds wallet_id only when the caller provides one.

        if transaction_id is not None:
            params["transaction_id"] = transaction_id
            # Adds transaction_id only when provided.

        return self.request(
            "GET",
            "/ledger/entries",
            params=params
        )
        # Sends the GET request with the constructed query parameters.
