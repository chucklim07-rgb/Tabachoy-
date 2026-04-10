"""
Core booking engine.

Orchestrates the full lifecycle for a single ReservationTarget:
  1. Waits precisely until the release window (via AtomicClock)
  2. Fires N parallel availability-check + book attempts (blitz mode)
  3. Returns the first success, or retries up to max_retries more times
  4. Logs every attempt with timing data

Each booking attempt is intentionally self-contained: it creates a fresh
platform session, checks availability, ranks slots, and attempts to book
the best one — all within a single async function call.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import timezone
from typing import Dict, List, Optional, Type

from tabachoy.models import (
    AvailableSlot,
    BookingResult,
    Platform,
    ReservationTarget,
    SystemConfig,
)
from tabachoy.platforms.base import BasePlatform
from tabachoy.platforms.opentable import OpenTablePlatform
from tabachoy.platforms.resy import ResyPlatform
from tabachoy.platforms.tock import TockPlatform
from tabachoy.booking.ranker import select_best_slot
from tabachoy.utils import logger as log
from tabachoy.utils.timing import AtomicClock

engine_logger = logging.getLogger(__name__)

_PLATFORM_MAP: Dict[Platform, Type[BasePlatform]] = {
    Platform.RESY: ResyPlatform,
    Platform.OPENTABLE: OpenTablePlatform,
    Platform.TOCK: TockPlatform,
}


class BookingEngine:
    """
    Executes reservation targets with maximum speed and reliability.

    Usage::

        engine = BookingEngine(config, clock)
        result = await engine.execute(target)
    """

    def __init__(self, config: SystemConfig, clock: AtomicClock) -> None:
        self.config = config
        self.clock = clock

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def execute(self, target: ReservationTarget) -> BookingResult:
        """
        Full booking flow for *target*.
        Waits for release time (if configured), then fires the blitz.
        """
        engine_logger.info(
            "Starting booking flow  restaurant=%s  dates=%s  platform=%s",
            target.restaurant_name,
            target.target_dates,
            target.platform,
        )

        if target.release_datetime:
            await self._wait_for_release(target)

        return await self._booking_blitz(target)

    # ------------------------------------------------------------------
    # Release-time precision wait
    # ------------------------------------------------------------------

    async def _wait_for_release(self, target: ReservationTarget) -> None:
        release = target.release_datetime
        if release.tzinfo is None:
            release = release.replace(tzinfo=timezone.utc)

        secs = self.clock.seconds_until(release)
        if secs > 0:
            log.log_waiting(
                target.restaurant_name,
                secs,
                release.strftime("%Y-%m-%d %H:%M:%S UTC"),
            )
            # Wake 2 s early for final prep, then spin-wait to exact moment
            await self.clock.sleep_until(release, pre_wake_seconds=2.0)
            while self.clock.seconds_until(release) > 0:
                await asyncio.sleep(0.001)

        log.log_blitz_start(target.restaurant_name)

    # ------------------------------------------------------------------
    # Parallel booking blitz
    # ------------------------------------------------------------------

    async def _booking_blitz(self, target: ReservationTarget) -> BookingResult:
        """
        Launch `target.parallel_attempts` concurrent booking attempts.
        Returns the first success. If all fail, retries up to max_retries.
        """
        # --- Initial parallel burst ---
        tasks = [
            asyncio.create_task(self._single_attempt(target, i))
            for i in range(target.parallel_attempts)
        ]

        last_result: Optional[BookingResult] = None
        pending = set(tasks)

        for coro in asyncio.as_completed(tasks):
            result = await coro
            last_result = result
            pending.discard(asyncio.current_task())
            if result.success:
                # Cancel remaining in-flight tasks
                for t in tasks:
                    if not t.done():
                        t.cancel()
                return result

        # --- Sequential retries ---
        for retry_idx in range(target.max_retries):
            await asyncio.sleep(target.retry_interval_seconds)
            engine_logger.info(
                "Retry %d/%d  restaurant=%s",
                retry_idx + 1,
                target.max_retries,
                target.restaurant_name,
            )
            attempt_num = target.parallel_attempts + retry_idx
            result = await self._single_attempt(target, attempt_num)
            last_result = result
            if result.success:
                return result

        return last_result or BookingResult(
            success=False,
            target_id=target.id,
            restaurant_name=target.restaurant_name,
            platform=target.platform,
            error="All attempts exhausted",
            attempts=target.parallel_attempts + target.max_retries,
        )

    # ------------------------------------------------------------------
    # Single attempt
    # ------------------------------------------------------------------

    async def _single_attempt(
        self, target: ReservationTarget, attempt_num: int
    ) -> BookingResult:
        """
        One complete check-availability → rank → book cycle.
        Opens a fresh platform session so parallel attempts don't share state.
        """
        t0 = time.monotonic()
        platform_cls = _PLATFORM_MAP.get(target.platform)
        if platform_cls is None:
            return BookingResult(
                success=False,
                target_id=target.id,
                restaurant_name=target.restaurant_name,
                error=f"Unsupported platform: {target.platform}",
                attempts=attempt_num + 1,
            )

        async with platform_cls(self.config.user_profile) as platform:
            await platform.authenticate()

            # Check availability across all target dates
            all_slots: List[AvailableSlot] = []
            for date in target.target_dates:
                log.log_attempt(
                    target.restaurant_name,
                    date,
                    target.time_preferences.preferred_times[0],
                    attempt_num + 1,
                )
                slots = await platform.get_availability(target, date)
                all_slots.extend(slots)

            log.log_availability(all_slots)

            if not all_slots:
                return BookingResult(
                    success=False,
                    target_id=target.id,
                    restaurant_name=target.restaurant_name,
                    platform=target.platform,
                    attempts=attempt_num + 1,
                    error="No slots available",
                    latency_ms=(time.monotonic() - t0) * 1000,
                )

            best = select_best_slot(all_slots, target)
            if best is None:
                return BookingResult(
                    success=False,
                    target_id=target.id,
                    restaurant_name=target.restaurant_name,
                    platform=target.platform,
                    attempts=attempt_num + 1,
                    error="No slots within acceptable time window",
                    latency_ms=(time.monotonic() - t0) * 1000,
                )

            result = await platform.book_slot(target, best)
            result.attempts = attempt_num + 1
            result.latency_ms = (time.monotonic() - t0) * 1000
            return result
