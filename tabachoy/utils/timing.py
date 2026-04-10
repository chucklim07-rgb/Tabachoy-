"""
Atomic clock synchronisation and precise timing utilities.

Syncs with public NTP servers so booking requests fire within
milliseconds of a reservation release window opening.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import ntplib

logger = logging.getLogger(__name__)


class AtomicClock:
    """
    Wraps ntplib to produce an accurate wall-clock offset and exposes
    helpers for sleeping until an exact UTC moment.
    """

    _NTP_SERVERS = [
        "time.cloudflare.com",
        "time.google.com",
        "pool.ntp.org",
        "time.windows.com",
    ]

    def __init__(self) -> None:
        self._offset: float = 0.0
        self._synced: bool = False
        self._client = ntplib.NTPClient()

    # ------------------------------------------------------------------
    # Sync
    # ------------------------------------------------------------------

    async def sync(self) -> bool:
        """
        Query NTP servers and store the local-clock offset.
        Tries servers in order; returns True on first success.
        """
        loop = asyncio.get_event_loop()
        for server in self._NTP_SERVERS:
            try:
                response: ntplib.NTPStats = await loop.run_in_executor(
                    None,
                    lambda s=server: self._client.request(s, version=3, timeout=3),
                )
                self._offset = response.offset
                self._synced = True
                logger.info(
                    "NTP sync OK  server=%s  offset=%.2fms",
                    server,
                    self._offset * 1000,
                )
                return True
            except Exception as exc:
                logger.debug("NTP server %s failed: %s", server, exc)

        logger.warning("All NTP servers failed — using system clock (offset=0)")
        return False

    # ------------------------------------------------------------------
    # Time helpers
    # ------------------------------------------------------------------

    def now_utc(self) -> datetime:
        """Current UTC datetime corrected for NTP offset."""
        return datetime.now(timezone.utc) + timedelta(seconds=self._offset)

    def timestamp(self) -> float:
        """Corrected Unix timestamp (seconds since epoch)."""
        return time.time() + self._offset

    def seconds_until(self, target: datetime) -> float:
        """Signed seconds from *now* to *target* (negative if past)."""
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        return (target - self.now_utc()).total_seconds()

    # ------------------------------------------------------------------
    # Precision sleep
    # ------------------------------------------------------------------

    async def sleep_until(
        self,
        target: datetime,
        pre_wake_seconds: float = 0.0,
    ) -> None:
        """
        Sleep until ``target - pre_wake_seconds``.

        Uses a two-phase approach:
        1. Coarse asyncio.sleep for most of the wait (re-syncs NTP 10 s out).
        2. 1 ms spin-wait for the final stretch to achieve sub-ms accuracy.
        """
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)

        wake_at = target - timedelta(seconds=pre_wake_seconds)

        remaining = self.seconds_until(wake_at)
        if remaining <= 0:
            return

        # Phase 1 — coarse sleep until 10 s before wake time
        if remaining > 10:
            await asyncio.sleep(remaining - 10)
            await self.sync()  # Re-sync close to release for max accuracy

        # Phase 2 — fine sleep for last 10 s
        remaining = self.seconds_until(wake_at)
        if remaining > 0.05:
            await asyncio.sleep(remaining - 0.01)

        # Phase 3 — 1 ms spin-wait for the final milliseconds
        while self.seconds_until(wake_at) > 0:
            await asyncio.sleep(0.001)

    @property
    def is_synced(self) -> bool:
        return self._synced

    @property
    def offset_ms(self) -> float:
        return self._offset * 1000
