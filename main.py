#!/usr/bin/env python3
"""
Tabachoy CLI — Elite Restaurant Reservation Sniper
===================================================

Usage examples
--------------
Generate an example config:
    python main.py init

Validate a config:
    python main.py validate --config config.json

Run the agent (waits for release times, then books):
    python main.py run --config config.json

Book immediately without waiting for a release window:
    python main.py book "Carbone" \\
        --restaurant-id 1505 \\
        --platform resy \\
        --date 2026-05-01 \\
        --time 19:00 --time 19:30 \\
        --party-size 2 \\
        --config config.json \\
        --now
"""
from __future__ import annotations

import asyncio
import sys

import click
from rich.panel import Panel
from rich.table import Table

from tabachoy.agent import ReservationAgent
from tabachoy.config import load_config, write_example_config
from tabachoy.models import Platform, ReservationTarget, TimeSlotPreference
from tabachoy.utils.logger import console, setup_logging

_BANNER = (
    "╔══════════════════════════════════════════╗\n"
    "║  🍽   TABACHOY  ·  Reservation Sniper    ║\n"
    "║     Striking with millisecond precision  ║\n"
    "╚══════════════════════════════════════════╝"
)


# -------------------------------------------------------------------------
# CLI group
# -------------------------------------------------------------------------

@click.group()
@click.option("--debug", is_flag=True, default=False, help="Enable debug logging")
def cli(debug: bool) -> None:
    """Tabachoy: elite restaurant reservation automation."""
    setup_logging("DEBUG" if debug else "INFO")


# -------------------------------------------------------------------------
# run
# -------------------------------------------------------------------------

@cli.command()
@click.option(
    "--config", "-c",
    required=True,
    help="Path to JSON config file",
)
def run(config: str) -> None:
    """
    Run the agent using a full config file.

    The agent schedules every active target, waits for release windows,
    fires the booking blitz, and exits once every target has been attempted.
    """
    console.print(Panel(_BANNER, style="cyan", expand=False))

    try:
        cfg = load_config(config)
    except (FileNotFoundError, Exception) as exc:
        console.print(f"[red]Config error: {exc}[/red]")
        sys.exit(1)

    if not cfg.targets:
        console.print(
            "[yellow]No targets defined. Run [bold]tabachoy init[/bold] "
            "to generate an example config.[/yellow]"
        )
        sys.exit(0)

    agent = ReservationAgent(cfg)
    results = asyncio.run(agent.run())
    _print_summary(results)

    if any(not r.success for r in results):
        sys.exit(1)


# -------------------------------------------------------------------------
# book  (quick CLI booking for a single restaurant)
# -------------------------------------------------------------------------

@cli.command()
@click.argument("restaurant_name")
@click.option("--restaurant-id", "-r", required=True, help="Platform restaurant ID or slug")
@click.option(
    "--platform", "-p",
    type=click.Choice(["resy", "opentable", "tock"]),
    default="resy",
    show_default=True,
)
@click.option("--date", "-d", required=True, multiple=True, help="Target date(s) YYYY-MM-DD")
@click.option(
    "--time", "-t",
    multiple=True,
    default=["19:00", "19:30", "20:00"],
    show_default=True,
    help="Preferred time(s) HH:MM",
)
@click.option("--party-size", "-s", default=2, show_default=True)
@click.option("--release", default=None, help='Release schedule e.g. "7d@00:00"')
@click.option("--config", "-c", default=None, help="Config file for credentials")
@click.option(
    "--now",
    is_flag=True,
    default=False,
    help="Book immediately (skip release-time wait)",
)
def book(
    restaurant_name: str,
    restaurant_id: str,
    platform: str,
    date: tuple,
    time: tuple,
    party_size: int,
    release: str | None,
    config: str | None,
    now: bool,
) -> None:
    """
    Quick-book a single restaurant from the command line.

    Credentials are loaded from --config or environment variables.
    """
    console.print(Panel(_BANNER, style="cyan", expand=False))

    cfg = load_config(config)

    target = ReservationTarget(
        restaurant_name=restaurant_name,
        restaurant_id=restaurant_id,
        platform=Platform(platform),
        target_dates=list(date),
        party_size=party_size,
        time_preferences=TimeSlotPreference(
            preferred_times=list(time),
            acceptable_window_minutes=90,
        ),
        release_schedule=release if not now else None,
    )
    cfg.targets = [target]

    agent = ReservationAgent(cfg)

    if now:
        result = asyncio.run(agent.book_now(target))
        _print_summary([result])
        if not result.success:
            sys.exit(1)
    else:
        results = asyncio.run(agent.run())
        _print_summary(results)
        if any(not r.success for r in results):
            sys.exit(1)


# -------------------------------------------------------------------------
# init
# -------------------------------------------------------------------------

@cli.command()
@click.argument("output", default="config.example.json")
def init(output: str) -> None:
    """Generate an annotated example configuration file."""
    write_example_config(output)
    console.print(f"[success]✓ Example config written → [bold]{output}[/bold][/success]")
    console.print("\nNext steps:")
    console.print(f"  1. Edit [bold]{output}[/bold] with your details")
    console.print(f"  2. Run:  [cyan]python main.py run --config {output}[/cyan]\n")


# -------------------------------------------------------------------------
# validate
# -------------------------------------------------------------------------

@cli.command()
@click.option("--config", "-c", required=True, help="Config file to validate")
def validate(config: str) -> None:
    """Validate a configuration file and print a summary."""
    try:
        cfg = load_config(config)
        console.print("[success]✓ Config valid[/success]")
        console.print(
            f"  User     : {cfg.user_profile.first_name} {cfg.user_profile.last_name} "
            f"<{cfg.user_profile.email}>"
        )
        console.print(f"  Targets  : {len(cfg.targets)}")
        for t in cfg.targets:
            console.print(
                f"    • [white]{t.restaurant_name}[/white]  "
                f"platform={t.platform}  "
                f"dates={t.target_dates}  "
                f"party={t.party_size}  "
                f"release={t.release_schedule or t.release_datetime or 'immediate'}"
            )
        console.print(f"  Channels : {[c.value for c in cfg.notifications.channels]}")
    except Exception as exc:
        console.print(f"[red]✗ Config invalid: {exc}[/red]")
        sys.exit(1)


# -------------------------------------------------------------------------
# Summary table helper
# -------------------------------------------------------------------------

def _print_summary(results: list) -> None:
    if not results:
        return

    table = Table(title="Booking Results", style="cyan", show_lines=True)
    table.add_column("Restaurant", style="white", no_wrap=True)
    table.add_column("Date")
    table.add_column("Time", style="bold")
    table.add_column("Party")
    table.add_column("Status", style="bold")
    table.add_column("Confirmation", style="green")
    table.add_column("Latency", style="dim")
    table.add_column("Attempts", style="dim")

    for r in results:
        if r.success:
            status = "[green]✅ Confirmed[/green]"
            conf = r.confirmation_number or "—"
        else:
            status = "[red]❌ Failed[/red]"
            conf = r.error or "unknown error"

        table.add_row(
            r.restaurant_name,
            r.date or "—",
            r.time or "—",
            str(r.party_size) if r.party_size else "—",
            status,
            conf,
            f"{r.latency_ms:.0f} ms" if r.latency_ms else "—",
            str(r.attempts),
        )

    console.print("\n")
    console.print(table)


# -------------------------------------------------------------------------
# Entry point
# -------------------------------------------------------------------------

if __name__ == "__main__":
    cli()
