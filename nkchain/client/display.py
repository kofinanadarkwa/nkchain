from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()


def show_data(data, title = "NKChain"):
    if isinstance(data, list):

        if not data:
            console.print("[yellow]No records found.[/yellow]")
            return
        
        keys = list(data[0].keys())
        table = Table(title=title, header_style="bold cyan")

        for key in keys:
            table.add_column(str(key).replace("_", " ").title(), overflow = "fold")

        for item in data:
            table.add_row(*(str(item.get(key, "")) for key in keys))
        console.print(table)

    elif isinstance(data, dict):
        lines = [f"[bold]{key.replace('_', ' ').title()}:[/bold] {value}" for key, value in data.items()]
        console.print(Panel("\n".join(lines), title=title, border_style="cyan"))

    else:
        console.print(data)


def show_success(message):
    console.print(f"[green]✓ {message}[/green]")


def ask_int(prompt):

    while True:
        raw = console.input(f"[cyan]{prompt}[/cyan] ").strip()

        try:

            value = int(raw)
            if value > 0:
                return value
            
        except ValueError:
            pass
        console.print("[red]Enter a positive whole number.[/red]")


def ask_amount(prompt):

    while True:
        raw = console.input(f"[cyan]{prompt}[/cyan] ").strip()

        try:
            from decimal import Decimal, InvalidOperation
            value = Decimal(raw)
            
            if value.is_finite() and value > 0:
                return format(value, "f")
        except (InvalidOperation, ValueError):
            pass
        console.print("[red]Enter a valid positive decimal amount.[/red]")
