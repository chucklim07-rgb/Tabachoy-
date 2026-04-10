"""
Structured, colour-coded console logging powered by Rich.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table
from rich.theme import Theme

if TYPE_CHECKING:
    from tabachoy.models import AvailableSlot, BookingResult

_THEME = Theme(
    {
        "repr.str": "white",
        "log.time": "dim cyan",
        "success": "bold green",
        "booking": "bold magenta",
        "warning": "bold yellow",
        "error": "bold red",
    }
)

console = Console(theme=_THEME, highlight=False)


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(message)s",
        datefmt="[%X]",
        handlers=[RichHandler(console=console, rich_tracebacks=True, markup=True)],
    )


# ------------------------------------------------------------------
# Structured log helpers
# ------------------------------------------------------------------

def log_attempt(restaurant: str, date: str, preferred_time: str, attempt: int) -> None:
    console.print(
        f"[cyan]⚡ attempt #{attempt}[/cyan]  "
        f"[white]{restaurant}[/white]  "
        f"[dim]{date} ~ {preferred_time}[/dim]"
    )


def log_availability(slots: list[AvailableSlot]) -> None:
    if not slots:
        console.print("[yellow]  → no slots available[/yellow]")
        return
    table = Table(title="Available Slots", style="cyan", show_lines=False)
    table.add_column("Date", style="white")
    table.add_column("Time", style="bold white")
    table.add_column("Type", style="dim")
    table.add_column("Slot ID", style="dim")
    for s in slots[:15]:
        table.add_row(s.date, s.time, s.slot_type or "Standard", s.slot_id[:12])
    console.print(table)


def log_success(result: BookingResult) -> None:
    console.print(
        "\n[success]✅  BOOKING CONFIRMED[/success]\n"
        f"  Restaurant  : [white]{result.restaurant_name}[/white]\n"
        f"  Date        : {result.date}\n"
        f"  Time        : [bold]{result.time}[/bold]\n"
        f"  Party size  : {result.party_size}\n"
        f"  Confirmation: [booking]{result.confirmation_number}[/booking]\n"
        f"  Platform    : {result.platform}\n"
        f"  Latency     : {result.latency_ms:.0f} ms\n"
        f"  Attempts    : {result.attempts}\n"
    )


def log_failure(result: BookingResult) -> None:
    console.print(
        f"[error]❌  BOOKING FAILED[/error]  "
        f"[white]{result.restaurant_name}[/white]  "
        f"— {result.error}  "
        f"(attempts: {result.attempts})"
    )


def log_waiting(restaurant: str, seconds: float, release_iso: str) -> None:
    console.print(
        f"[cyan]⏰  Waiting {seconds:,.1f}s for release[/cyan]  "
        f"[white]{restaurant}[/white]  "
        f"[dim]{release_iso}[/dim]"
    )


def log_blitz_start(restaurant: str) -> None:
    console.print(
        f"\n[success]🚀  RELEASE TIME — FIRING BLITZ[/success]  "
        f"[white]{restaurant}[/white]\n"
    )
