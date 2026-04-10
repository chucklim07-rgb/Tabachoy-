"""
ReservationAgent — top-level orchestrator.

This is the entry point for all booking activity.  It:
  1. Syncs the atomic clock with NTP
  2. Schedules every active ReservationTarget
  3. Fires booking blitzes at exact release times
  4. Sends notifications via all configured channels
  5. Returns structured results

Usage::

    from tabachoy.agent import ReservationAgent
    from tabachoy.config import load_config

    config = load_config("config.json")
    agent  = ReservationAgent(config)
    results = asyncio.run(agent.run())
"""
from __future__ import annotations

import asyncio
import logging
from typing import List

from tabachoy.booking.engine import BookingEngine
from tabachoy.models import BookingResult, ReservationTarget, SystemConfig
from tabachoy.notifications.notifier import Notifier
from tabachoy.scheduler import ReservationScheduler
from tabachoy.utils import logger as log
from tabachoy.utils.timing import AtomicClock

agent_logger = logging.getLogger(__name__)


class ReservationAgent:
    """
    Elite reservation automation agent.

    Coordinates the atomic clock, booking engine, scheduler, and
    notification system into a single high-level async workflow.
    """

    def __init__(self, config: SystemConfig) -> None:
        self.config = config
        self.clock = AtomicClock()
        self.engine = BookingEngine(config, self.clock)
        self.notifier = Notifier(config.notifications)
        self.scheduler = ReservationScheduler(self.clock)
        self.results: List[BookingResult] = []

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        """Sync NTP clock. Called automatically by run()."""
        log.console.print("[cyan]🕐 Syncing clock with NTP...[/cyan]")
        synced = await self.clock.sync()
        if synced:
            log.console.print(
                f"[success]  ✓ Clock synced  "
                f"offset={self.clock.offset_ms:+.2f} ms[/success]"
            )
        else:
            log.console.print(
                "[yellow]  ⚠ NTP sync failed — using system clock[/yellow]"
            )

    # ------------------------------------------------------------------
    # Main run loop
    # ------------------------------------------------------------------

    async def run(self) -> List[BookingResult]:
        """
        Schedule and execute all active reservation targets.
        Returns the list of BookingResult objects when every target has
        been attempted (or the run is cancelled).
        """
        await self.initialize()

        active = [t for t in self.config.targets if t.active]
        if not active:
            log.console.print("[yellow]No active targets. Add targets to your config.[/yellow]")
            return []

        log.console.print(
            f"\n[cyan]🎯 Targeting [bold]{len(active)}[/bold] reservation(s)...[/cyan]\n"
        )

        # Sort by priority (1 = highest) so highest-priority fires first
        active.sort(key=lambda t: t.priority)

        for target in active:
            await self.scheduler.schedule(target, self._book_and_notify)

        await self.scheduler.run_all()
        return self.results

    # ------------------------------------------------------------------
    # Immediate single-target booking (used by CLI `book --now`)
    # ------------------------------------------------------------------

    async def book_now(self, target: ReservationTarget) -> BookingResult:
        """Book a single target immediately, bypassing any release schedule."""
        await self.initialize()
        return await self._book_and_notify(target)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _book_and_notify(self, target: ReservationTarget) -> BookingResult:
        result = await self.engine.execute(target)
        self.results.append(result)

        if result.success:
            log.log_success(result)
        else:
            log.log_failure(result)

        await self.notifier.notify(result)
        return result
