"""
Tock (exploretock.com) platform integration.

Authentication
--------------
Supply ``tock_session_token`` in UserProfile. Obtain it by logging into
exploretock.com in a browser and copying the ``Authorization: Bearer …``
token from any authenticated API request in dev-tools.

restaurant_id should be the Tock business/venue slug or numeric ID
(visible in the URL: exploretock.com/SLUG).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from tabachoy.models import AvailableSlot, BookingResult, Platform, ReservationTarget, UserProfile
from tabachoy.platforms.base import BasePlatform

logger = logging.getLogger(__name__)


class TockPlatform(BasePlatform):
    PLATFORM_NAME = "tock"
    _API_BASE = "https://www.exploretock.com"

    def __init__(self, user_profile: UserProfile, **kwargs: Any) -> None:
        super().__init__(user_profile, **kwargs)
        self._session_token: Optional[str] = user_profile.tock_session_token

    # ------------------------------------------------------------------
    # Headers
    # ------------------------------------------------------------------

    def _default_headers(self) -> dict:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/123.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": "https://www.exploretock.com",
            "Referer": "https://www.exploretock.com/",
        }
        if self._session_token:
            headers["Authorization"] = f"Bearer {self._session_token}"
        return headers

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------

    async def authenticate(self) -> bool:
        if not self._session_token:
            logger.warning(
                "No tock_session_token provided. "
                "Copy Authorization Bearer token from exploretock.com dev-tools."
            )
            return False
        return True

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    async def get_availability(
        self, target: ReservationTarget, date: str
    ) -> List[AvailableSlot]:
        params = {
            "businessId": target.restaurant_id,
            "date": date,
            "size": str(target.party_size),
            "time": target.time_preferences.preferred_times[0],
        }
        try:
            async with self._session.get(
                f"{self._API_BASE}/api/experiences",
                params=params,
                headers=self._default_headers(),
            ) as resp:
                if resp.status != 200:
                    logger.warning("Tock availability HTTP %s for %s", resp.status, date)
                    return []
                data = await resp.json()
                return self._parse_availability(data, date)
        except Exception as exc:
            logger.error("Tock availability error: %s", exc)
            return []

    def _parse_availability(
        self, data: Any, date: str
    ) -> List[AvailableSlot]:
        slots: List[AvailableSlot] = []
        experiences = data if isinstance(data, list) else data.get("experiences", [])
        try:
            for exp in experiences:
                exp_id = str(exp.get("id", ""))
                exp_name = exp.get("name", "Standard")
                for ts in exp.get("availableTimeSlots", [exp]):
                    raw_time: str = ts.get("startTime", ts.get("time", ""))
                    time_str = raw_time[:5] if raw_time else ""
                    slot_id = str(ts.get("id", exp_id))
                    if time_str:
                        slots.append(
                            AvailableSlot(
                                slot_id=slot_id,
                                date=date,
                                time=time_str,
                                party_size=ts.get("guestCount", 0),
                                slot_type=exp_name,
                                raw_data=ts,
                            )
                        )
        except Exception as exc:
            logger.error("Tock parse error: %s", exc)
        return slots

    # ------------------------------------------------------------------
    # Booking
    # ------------------------------------------------------------------

    async def book_slot(
        self, target: ReservationTarget, slot: AvailableSlot
    ) -> BookingResult:
        result = BookingResult(
            success=False,
            target_id=target.id,
            restaurant_name=target.restaurant_name,
            platform=Platform.TOCK,
            date=slot.date,
            time=slot.time,
            party_size=target.party_size,
        )

        if not self._session_token:
            result.error = "No tock_session_token — cannot book"
            return result

        payload = {
            "experienceId": slot.slot_id,
            "date": slot.date,
            "time": slot.time,
            "guestCount": target.party_size,
            "customer": {
                "firstName": self.user.first_name,
                "lastName": self.user.last_name,
                "email": self.user.email,
                "phone": self.user.phone,
            },
            "notes": target.notes,
        }

        try:
            async with self._session.post(
                f"{self._API_BASE}/api/reservations",
                json=payload,
                headers=self._default_headers(),
            ) as resp:
                data = await resp.json()
                if resp.status in (200, 201):
                    result.success = True
                    result.confirmation_number = str(
                        data.get("id", data.get("confirmationNumber", ""))
                    )
                    result.raw_response = data
                else:
                    result.error = data.get("error", data.get("message", f"HTTP {resp.status}"))
        except Exception as exc:
            result.error = str(exc)

        return result
