
from rich.console import Console
# Imports Console from the Rich library.
#
# Console provides enhanced terminal input and output.
# It supports colours, formatting, tables and other
# visual elements in the command-line interface.


from rich.panel import Panel
# Imports Panel, which allows information to be displayed
# inside a bordered terminal panel.


from rich.table import Table
# Imports Table, which allows structured information
# to be displayed in rows and columns.


console = Console()
# Creates a Console object.
#
# This object will be reused throughout the file
# to display information and collect user input.


def show_data(data, title="NKChain"):
    # Defines a function responsible for displaying data.
    #
    # data: The information that should be displayed.
    # title: The heading displayed above the information.
    # Defaults to "NKChain".

    if isinstance(data, list):
        # Checks whether the supplied data is a Python list.
        #
        # This is useful when the backend returns multiple
        # records, such as a list of users or transactions.

        if not data:
            # Checks whether the list is empty.
            #
            # An empty list means there are no records to display.

            console.print("[yellow]No records found.[/yellow]")
            # Displays a yellow message in the terminal.
            #
            # Rich interprets [yellow] as a colour formatting tag.

            return
            # Exits the function immediately.
            # There is no reason to construct an empty table.

        keys = list(data[0].keys())
        # Extracts the dictionary keys from the first item.
        #
        # Example:
        # data = [
        #     {"id": 1, "username": "Nana"},
        #     {"id": 2, "username": "Kwame"}
        # ]
        #
        # data[0].keys() returns:
        # dict_keys(["id", "username"])
        #
        # list() converts those keys into a regular Python list.

        table = Table(title=title, header_style="bold cyan")
        # Creates a Rich table.
        #
        # title sets the table heading.
        # header_style makes the column headings bold and cyan.

        for key in keys:
            # Iterates through the dictionary keys.
            #
            # Each key will become a column in the table.

            table.add_column(
                str(key).replace("_", " ").title(),
                overflow="fold"
            )
            # Creates a table column for each key.
            #
            # Example:
            # "wallet_id" becomes "Wallet Id".
            #
            # str() ensures the column name is a string.
            # replace() converts underscores into spaces.
            # title() capitalizes the words.
            #
            # overflow="fold" allows long content to wrap
            # instead of simply overflowing the column.

        for item in data:
            # Iterates through every dictionary in the list.
            #
            # Each dictionary represents one record.

            table.add_row(
                *(str(item.get(key, "")) for key in keys)
            )
            # Adds a row to the table.
            #
            # item.get(key, "") retrieves the value associated
            # with a key.
            #
            # If the key doesn't exist, it returns an empty string.
            #
            # str() converts the value into a string because
            # Rich table cells display textual content.
            #
            # The generator expression produces the cell values.
            # The * operator unpacks those values into add_row().
            #
            # Example:
            # table.add_row("1", "Nana")

        console.print(table)
        # Displays the completed table in the terminal.


    elif isinstance(data, dict):
        # Checks whether the supplied data is a dictionary.
        #
        # This is useful when the backend returns a single record,
        # such as one wallet or one transaction.

        lines = [
            f"[bold]{key.replace('_', ' ').title()}:[/bold] {value}"
            for key, value in data.items()
        ]
        # Iterates through each key-value pair in the dictionary.
        #
        # Example:
        # {"wallet_id": 1, "asset": "USDT"}
        #
        # Produces:
        # Wallet Id: 1
        # Asset: USDT
        #
        # The keys are displayed in bold.
        # Each formatted entry becomes an item in the lines list.

        console.print(
            Panel("\n".join(lines), title=title, border_style="cyan")
        )
        # Joins all formatted lines into one string.
        #
        # "\n" inserts a newline between each entry.
        #
        # Panel displays the information inside a bordered box.
        # title sets the panel heading.
        # border_style sets the border colour to cyan.


    else:
        # Handles any data that is neither a list nor a dictionary.
        #
        # Examples could include a string, integer or boolean.

        console.print(data)
        # Displays the supplied data directly.


def show_success(message):
    # Defines a function for displaying successful operations.
    #
    # message contains the success message to display.

    console.print(f"[green]✓ {message}[/green]")
    # Displays a green checkmark followed by the message.
    #
    # Rich interprets [green] as green terminal text.


def ask_int(prompt):
    # Defines a function that asks the user to enter
    # a positive whole number.
    #
    # prompt contains the question displayed to the user.

    while True:
        # Creates an infinite loop.
        #
        # The loop continues until the user provides
        # a valid positive integer.

        raw = console.input(f"[cyan]{prompt}[/cyan] ").strip()
        # Displays the prompt in cyan and collects user input.
        #
        # console.input() returns the user's input as a string.
        #
        # strip() removes leading and trailing whitespace.
        #
        # Example:
        # "  25  " becomes "25".

        try:
            # Starts a block where potentially invalid
            # integer conversion is attempted.

            value = int(raw)
            # Converts the user's input from a string to an integer.
            #
            # Example:
            # "25" becomes 25.
            #
            # If the user enters "hello" or "2.5",
            # Python raises a ValueError.

            if value > 0:
                # Checks whether the integer is positive.

                return value
                # Returns the validated integer.
                #
                # Returning exits both the function and the loop.

        except ValueError:
            # Handles invalid integer conversion.
            #
            # pass means Python does nothing here.
            # Execution continues after the try/except block.

            pass

        console.print("[red]Enter a positive whole number.[/red]")
        # Displays an error message when the input is invalid.
        #
        # If the input was valid but zero or negative,
        # execution also reaches this message.
        #
        # The loop then repeats.


def ask_amount(prompt):
    # Defines a function that asks the user to enter
    # a valid positive decimal amount.
    #
    # This is particularly important for financial applications.

    while True:
        # Continues asking until the user provides
        # an acceptable decimal amount.

        raw = console.input(f"[cyan]{prompt}[/cyan] ").strip()
        # Displays the prompt and collects the user's input.
        # Removes surrounding whitespace.

        try:
            from decimal import Decimal, InvalidOperation
            # Imports Decimal and InvalidOperation.
            #
            # Decimal is used for accurate decimal arithmetic.
            # InvalidOperation represents certain invalid
            # Decimal operations or conversions.

            value = Decimal(raw)
            # Converts the user's input into a Decimal object.
            #
            # Example:
            # Decimal("100.50")
            #
            # Decimal is preferable to float for financial
            # amounts because it avoids binary floating-point
            # representation errors.


            if value.is_finite() and value > 0:
                # Checks two conditions.
                #
                # 1. is_finite() ensures the amount is not:
                #    NaN, Infinity or negative Infinity.
                #
                # 2. value > 0 ensures the amount is positive.
                #
                # Both conditions must be true.

                return format(value, "f")
                # Converts the Decimal into a fixed-point string.
                #
                # Example:
                # Decimal("100.50") becomes "100.50".
                #
                # Using "f" avoids scientific notation.
                #
                # Returning a string also avoids converting
                # the financial amount into a float.

        except (InvalidOperation, ValueError):
            # Handles invalid decimal input.
            #
            # Examples:
            # "hello"
            # "abc"
            #
            # pass allows the program to continue
            # to the error message.

            pass

        console.print("[red]Enter a valid positive decimal amount.[/red]")
        # Displays an error message and allows the user
        # to try again.
