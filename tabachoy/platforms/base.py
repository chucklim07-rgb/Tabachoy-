"""
Abstract base class that every reservation platform adapter must implement.

Platforms are used as async context managers so sessions are always cleaned up:

    async with ResyPlatform(user_profile) as platform:
        await platform.authenticate()
        slots = await platform.get_availability(target, "2026-04-15")
        result = await platform.book_slot(target, slots[0])
"""
from __future__ import annotations

import abc
import asyncio
import logging
from typing import List, Optional

import aiohttp

from tabachoy.models import AvailableSlot, BookingResult, ReservationTarget, UserProfile

logger = logging.getLogger(__name__)


class BasePlatform(abc.ABC):
    PLATFORM_NAME = "base"

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def __init__(
        self,
        user_profile: UserProfile,
        session: Optional[aiohttp.ClientSession] = None,
    ) -> None:
        self.user = user_profile
        self._session = session
        self._owns_session = session is None
        self._authenticated = False

    async def __aenter__(self) -> "BasePlatform":
        if self._session is None:
            connector = aiohttp.TCPConnector(
                limit=20,
                ttl_dns_cache=300,
                enable_cleanup_closed=True,
            )
            self._session = aiohttp.ClientSession(
                connector=connector,
                timeout=aiohttp.ClientTimeout(total=10, connect=3),
                headers=self._default_headers(),
            )
        return self

    async def __aexit__(self, *_args: object) -> None:
        if self._owns_session and self._session and not self._session.closed:
            await self._session.close()

    # ------------------------------------------------------------------
    # Abstract interface
    # ------------------------------------------------------------------

    @abc.abstractmethod
    def _default_headers(self) -> dict:
        """Return base HTTP headers for every request on this platform."""

    @abc.abstractmethod
    async def authenticate(self) -> bool:
        """Validate / refresh auth tokens. Returns True if ready to book."""

    @abc.abstractmethod
    async def get_availability(
        self, target: ReservationTarget, date: str
    ) -> List[AvailableSlot]:
        """Return all open slots for *target* on *date* (YYYY-MM-DD)."""

    @abc.abstractmethod
    async def book_slot(
        self, target: ReservationTarget, slot: AvailableSlot
    ) -> BookingResult:
        """Attempt to book *slot*. Returns a BookingResult (success or failure)."""

    # ------------------------------------------------------------------
    # Convenience
    # ------------------------------------------------------------------

    async def get_multi_date_availability(
        self, target: ReservationTarget
    ) -> List[AvailableSlot]:
        """Check availability across all target dates concurrently."""
        tasks = [self.get_availability(target, d) for d in target.target_dates]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        slots: List[AvailableSlot] = []
        for r in results:
            if isinstance(r, list):
                slots.extend(r)
            elif isinstance(r, Exception):
                logger.warning("Availability check error: %s", r)
        return slots
