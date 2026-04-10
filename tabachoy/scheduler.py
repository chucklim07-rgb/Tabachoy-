"""
Release-time scheduling.

Tracks when reservation slots open for each target restaurant and schedules
the booking blitz to fire at the exact right moment.

Release schedule format
-----------------------
"{N}d@{HH:MM}"  — N days before the target date, at HH:MM UTC.

Examples
--------
"7d@00:00"   → slots release 7 days before the target date at midnight UTC
"30d@10:00"  → slots release 30 days before the target date at 10:00 AM UTC
"1d@09:00"   → slots release 1 day before the target date at 09:00 AM UTC
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, List

from tabachoy.models import ReservationTarget
from tabachoy.utils.timing import AtomicClock

scheduler_logger = logging.getLogger(__name__)


class ReleaseSchedule:
    """Parse and compute release datetimes from schedule strings."""

    _PATTERN = re.compile(r"^(\d+)d@(\d{2}):(\d{2})$")

    @classmethod
    def parse(cls, schedule: str, target_date: str) -> datetime:
        """
        Return the UTC datetime when reservations open for *target_date*
        given a *schedule* string like "7d@00:00".
        """
        m = cls._PATTERN.match(schedule.strip())
        if not m:
            raise ValueError(
                f"Invalid release schedule '{schedule}'. "
                "Expected format: '{N}d@{HH}:{MM}' e.g. '7d@00:00'"
            )
        days_advance = int(m.group(1))
        hour = int(m.group(2))
        minute = int(m.group(3))

        target_dt = datetime.strptime(target_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        release_dt = target_dt - timedelta(days=days_advance)
        return release_dt.replace(hour=hour, minute=minute, second=0, microsecond=0)


BookingCallback = Callable[[ReservationTarget], Awaitable[object]]


class ReservationScheduler:
    """
    Schedules booking callbacks to fire precisely at each target's
    reservation release time.

    All scheduled jobs run concurrently; call ``run_all()`` to await them.
    """

    def __init__(self, clock: AtomicClock) -> None:
        self.clock = clock
        self._tasks: List[asyncio.Task] = []

    async def schedule(
        self,
        target: ReservationTarget,
        callback: BookingCallback,
    ) -> None:
        """
        Determine release time for *target*, then either:
        - Schedule a timed task (if release is in the future), or
        - Call *callback* immediately (if release already passed or unset).
        """
        release = self._resolve_release(target)

        if release is None:
            scheduler_logger.info(
                "No release schedule for '%s' — booking immediately",
                target.restaurant_name,
            )
            await callback(target)
            return

        # Store resolved release time back on the target for the engine
        target.release_datetime = release

        secs = self.clock.seconds_until(release)
        if secs < -60:
            scheduler_logger.warning(
                "Release window already passed for '%s' (%.0f s ago) — booking now",
                target.restaurant_name,
                -secs,
            )
            await callback(target)
            return

        scheduler_logger.info(
            "Scheduled '%s': release in %.0f s at %s",
            target.restaurant_name,
            max(0, secs),
            release.strftime("%Y-%m-%d %H:%M:%S UTC"),
        )
        task = asyncio.create_task(
            self._timed_booking(target, release, callback),
            name=f"booking-{target.restaurant_name}",
        )
        self._tasks.append(task)

    async def run_all(self) -> None:
        """Await all scheduled booking tasks."""
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_release(self, target: ReservationTarget) -> datetime | None:
        """Return resolved release datetime, or None if not configured."""
        if target.release_datetime:
            dt = target.release_datetime
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        if target.release_schedule and target.target_dates:
            return ReleaseSchedule.parse(
                target.release_schedule, target.target_dates[0]
            )
        return None

    async def _timed_booking(
        self,
        target: ReservationTarget,
        release: datetime,
        callback: BookingCallback,
    ) -> None:
        await self.clock.sleep_until(release)
        await callback(target)
