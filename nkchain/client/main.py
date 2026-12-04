
from uuid import uuid4
# Imports uuid4, which generates universally unique identifiers (UUIDs).
#
# Used here to generate unique references for development funding
# operations when the user does not provide their own reference.


from rich.panel import Panel
# Imports Panel to display the menu inside a bordered terminal panel.


from rich.prompt import Prompt
# Imports Prompt, which provides formatted terminal input
# and supports input restrictions such as allowed choices.


from rich.table import Table
# Imports Table to display the available menu operations
# in a structured table.


from client.api_client import APIError, NKChainClient
# Imports:
# APIError: The custom exception used for API communication errors.
# NKChainClient: The client responsible for sending HTTP requests
# to the NKChain backend.


from client.display import ask_amount, ask_int, console, show_data
# Imports reusable display and input functions.
#
# ask_amount: Collects a valid positive decimal amount.
# ask_int: Collects a positive integer.
# console: Shared Rich Console object.
# show_data: Displays backend responses in readable formats.


MENU = [
    # Defines the available operations in the CLI.
    #
    # Each item is a tuple containing:
    # 1. The menu option.
    # 2. The description displayed to the user.

    ("1", "Create user"),
    ("2", "View users"),
    ("3", "Create wallet"),
    ("4", "View wallet details"),
    ("5", "Check wallet balance"),
    ("6", "Transfer funds"),
    ("7", "View transaction history"),
    ("8", "View ledger entries"),
    ("9", "Fund wallet (development/demo)"),
    ("0", "Exit"),
]


def show_menu():
    # Defines a function responsible for displaying
    # the available CLI operations.

    table = Table(title="NKChain", header_style="bold cyan")
    # Creates a Rich table with the title NKChain.
    # The column headings will be bold and cyan.

    table.add_column("Option", style="bold")
    # Creates the first column for menu numbers.

    table.add_column("Operation")
    # Creates the second column for operation descriptions.

    for key, label in MENU:
        # Iterates through each tuple in MENU.
        #
        # key receives the option number.
        # label receives the operation description.

        table.add_row(key, label)
        # Adds each menu option as a row in the table.

    console.print(Panel(table))
    # Displays the completed menu inside a bordered panel.


def run():
    # Main function responsible for controlling the CLI application.
    #
    # It initializes the API client, checks backend availability,
    # displays the menu, dispatches user selections and handles errors.

    api = NKChainClient()
    # Creates an NKChainClient instance.
    #
    # This establishes the reusable HTTP client through which
    # the CLI communicates with the FastAPI backend.

    try:
        # Attempts to check whether the backend is reachable.

        # Check backend availability without displaying connection details.
        api.health()
        # Sends a GET request to the backend's health endpoint.
        #
        # If the backend is unavailable, the client raises APIError.

    except APIError as exc:
        # Handles a failure to communicate with the backend.

        console.print(f"[red]{exc}[/red]")
        # Displays the error in red.

        api.close()
        # Closes the HTTP client and releases its resources.

        return
        # Exits run() because there is no point displaying
        # the menu when the backend cannot be reached.


    actions = {
        # Maps menu option numbers to their corresponding functions.
        #
        # This is a dispatch dictionary.
        # It allows the program to select which function to execute
        # based on the user's menu selection.

        "1": create_user,
        "2": view_users,
        "3": create_wallet,
        "4": view_wallet,
        "5": check_balance,
        "6": transfer,
        "7": transaction_history,
        "8": ledger_entries,
        "9": fund,
    }


    try:
        # Starts a protected section of the CLI application.
        # The finally block below ensures the API client is closed
        # when this section exits.

        while True:
            # Creates the main application loop.
            #
            # The menu keeps appearing until the user selects
            # the exit option or the application is interrupted.

            show_menu()
            # Displays the menu.

            choice = Prompt.ask(
                "Select an option",
                choices=[x[0] for x in MENU],
                default="0",
                show_choices=False,
                show_default=False,
            )
            # Collects the user's menu selection.
            #
            # choices=[x[0] for x in MENU] extracts the first
            # element of each MENU tuple.
            #
            # The permitted choices are therefore:
            # "1", "2", "3", ..., "9", "0".
            #
            # Invalid selections are rejected by Rich Prompt.
            #
            # default="0" makes exit the default selection.
            #
            # show_choices=False hides the list of allowed choices
            # from the input prompt.
            #
            # show_default=False hides the displayed default value.


            if choice == "0":
                # Checks whether the user selected Exit.

                console.print("[bold cyan]Session ended.[/bold cyan]")
                # Displays a session termination message.

                break
                # Exits the while loop.


            try:
                # Starts a block for executing the selected operation.

                actions[choice](api)
                # Looks up the function associated with the chosen option
                # and executes it.
                #
                # The API client is passed as an argument.
                #
                # Example:
                # If choice == "1", this becomes:
                # create_user(api)
                #
                # This is called function dispatch.


            except APIError as exc:
                # Catches errors raised when an API request fails.

                console.print(f"[red]{exc}[/red]")
                # Displays the API error without terminating
                # the entire CLI application.
                #
                # The user can return to the menu and try again.


            except KeyboardInterrupt:
                # Handles Ctrl+C during execution of the selected action.

                console.print("\n[yellow]Operation cancelled.[/yellow]")
                # Displays an operation cancellation message.
                #
                # The program then returns to the menu.


    finally:
        # This block executes when the protected section exits,
        # whether normally or because of an exception.

        api.close()
        # Closes the HTTP client and releases its resources.
        #
        # This prevents the application from leaving
        # its HTTP client open unnecessarily.


def create_user(api):
    # Handles the Create User menu operation.

    username = Prompt.ask("Username").strip()
    # Requests a username from the user.
    # strip() removes surrounding whitespace.

    if not username:
        # Checks whether the username is empty.

        console.print("[red]Username cannot be empty.[/red]")
        # Displays an error message.

        return
        # Stops the function without sending an API request.

    show_data(api.create_user(username), "User created")
    # Calls the API client to create the user.
    #
    # The returned backend response is passed to show_data()
    # for formatted display.


def view_users(api):
    # Handles the View Users menu operation.

    show_data(api.list_users(), "Users")
    # Requests the list of users from the backend
    # and displays the response.


def create_wallet(api):
    # Handles the Create Wallet menu operation.

    user_id = ask_int("User ID")
    # Collects the ID of the user who will own the wallet.
    # ask_int() ensures it is a positive whole number.

    asset = Prompt.ask("Asset symbol", default="USDT").strip().upper()
    # Collects the asset symbol.
    #
    # strip() removes surrounding whitespace.
    # upper() converts the symbol to uppercase.
    #
    # Example:
    # "usdt" becomes "USDT".
    #
    # This only normalizes the input.
    # The backend must still verify that the asset is supported.

    show_data(api.create_wallet(user_id, asset), "Wallet created")
    # Sends the wallet creation request to the backend
    # and displays the response.


def view_wallet(api):
    # Handles the View Wallet Details menu operation.

    wallet_id = ask_int("Wallet ID")
    # Collects a positive wallet ID.

    show_data(api.get_wallet(wallet_id), "Wallet details")
    # Requests the wallet details from the backend
    # and displays the response.


def check_balance(api):
    # Handles the Check Wallet Balance menu operation.

    wallet_id = ask_int("Wallet ID")
    # Collects the wallet ID.

    show_data(
        api.get_balance(wallet_id),
        "Ledger-derived wallet balance"
    )
    # Requests the wallet's balance.
    #
    # The title indicates that the displayed balance
    # is derived from ledger entries rather than simply
    # trusting a stored wallet balance field.


def transfer(api):
    # Handles the Transfer Funds menu operation.

    sender = ask_int("Sender wallet ID")
    # Collects the ID of the wallet sending the funds.

    receiver = ask_int("Receiver wallet ID")
    # Collects the ID of the wallet receiving the funds.

    asset = Prompt.ask("Asset", default="USDT").strip().upper()
    # Collects and normalizes the asset symbol.

    amount = ask_amount("Amount")
    # Collects a valid positive decimal amount.
    # The amount is returned as a string to preserve
    # its decimal representation when sent through JSON.

    reference = Prompt.ask(
        "Reference (leave blank to generate one)",
        default=""
    ).strip() or None
    # Asks the user for an optional transaction reference.
    #
    # If the user enters a reference, it is retained.
    #
    # If the user leaves it blank, the empty string is
    # converted into None.
    #
    # This allows the API client/backend to handle
    # the absence of a supplied reference.

    result = api.transfer(sender, receiver, asset, amount, reference)
    # Calls the API client to submit the transfer request.
    #
    # The client sends the request to the FastAPI backend.
    # The backend's transfer service performs the actual
    # financial operation.

    show_data(result, "Transfer result")
    # Displays the result returned by the backend.


def transaction_history(api):
    # Handles the View Transaction History menu operation.

    limit = ask_int("Maximum records (1–500)")
    # Collects the maximum number of transactions to retrieve.
    # ask_int() ensures the input is a positive integer.

    if limit > 500:
        # Enforces the CLI's maximum requested record count.

        console.print("[red]Maximum is 500.[/red]")
        # Displays an error if the user exceeds the limit.

        return
        # Stops the function without making an API request.

    show_data(
        api.list_transactions(limit),
        "Transaction history"
    )
    # Requests the transaction history with the specified limit
    # and displays the returned records.


def ledger_entries(api):
    # Handles the View Ledger Entries menu operation.

    raw_wallet = Prompt.ask(
        "Filter by wallet ID (blank for all)",
        default=""
    ).strip()
    # Asks the user whether they want to filter ledger entries
    # by a particular wallet.
    #
    # The value is initially collected as a string.
    # An empty string means no wallet filter is requested.

    raw_tx = Prompt.ask(
        "Filter by transaction ID (blank for all)",
        default=""
    ).strip()
    # Asks the user whether they want to filter entries
    # by a particular transaction.
    #
    # Again, an empty string means no filter is requested.


    try:
        # Attempts to convert the supplied IDs into integers.

        wallet_id = int(raw_wallet) if raw_wallet else None
        # If raw_wallet contains a value, convert it to an integer.
        # Otherwise, use None.

        transaction_id = int(raw_tx) if raw_tx else None
        # Performs the same conversion for the transaction ID.

        if wallet_id is not None and wallet_id <= 0:
            # Checks whether a supplied wallet ID is positive.

            raise ValueError
            # Manually raises ValueError if the ID is invalid.

        if transaction_id is not None and transaction_id <= 0:
            # Checks whether a supplied transaction ID is positive.

            raise ValueError
            # Raises ValueError if the ID is invalid.


    except ValueError:
        # Handles invalid integer conversions and non-positive IDs.

        console.print("[red]IDs must be positive whole numbers.[/red]")
        # Displays an error message.

        return
        # Exits without sending the request.


    show_data(
        api.list_ledger_entries(wallet_id, transaction_id),
        "Ledger entries"
    )
    # Requests ledger entries using the optional filters.
    #
    # If both IDs are None, the request retrieves entries
    # without those filters.


def fund(api):
    # Handles the Fund Wallet menu operation.
    #
    # This operation is intended for development/demo purposes.

    console.print(
        "[yellow]Development/demo only: "
        "this endpoint creates ledger funding entries.[/yellow]"
    )
    # Warns the user that this is a development/demo operation.
    #
    # Funding a wallet should not be treated as an unrestricted
    # production mechanism.

    wallet_id = ask_int("Wallet ID")
    # Collects the wallet that will receive the funding.

    amount = ask_amount("Funding amount")
    # Collects a valid positive decimal amount.

    reference = Prompt.ask(
        "Unique funding reference",
        default=f"demo-fund-{uuid4()}"
    )
    # Requests a unique funding reference.
    #
    # uuid4() generates a random UUID.
    #
    # Example:
    # demo-fund-550e8400-e29b-41d4-a716-446655440000
    #
    # If the user does not supply a reference,
    # the generated reference is used as the default.

    show_data(
        api.fund_wallet(wallet_id, amount, reference),
        "Funding result"
    )
    # Sends the funding request to the backend
    # and displays the response.


if __name__ == "__main__":
    # Checks whether this Python file is being executed directly.
    #
    # When a Python file is executed directly,
    # Python assigns "__main__" to its __name__ variable.
    #
    # When the file is imported by another Python module,
    # __name__ contains the module's name instead.

    run()
    # Starts the NKChain CLI application only when
    # this file is executed directly.
