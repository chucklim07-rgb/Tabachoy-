"""
OpenTable platform integration.

OpenTable's public-facing API is not officially documented but the endpoints
used here are derived from their web app network traffic.

Authentication
--------------
Supply ``opentable_session_token`` in UserProfile (copy the ``OT-Agent-Id``
or session cookie value from an authenticated opentable.com session).

restaurant_id should be the numeric OpenTable restaurant ID (visible in the
URL: opentable.com/r/some-restaurant-new-york?rid=XXXXX).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from tabachoy.models import AvailableSlot, BookingResult, Platform, ReservationTarget, UserProfile
from tabachoy.platforms.base import BasePlatform

logger = logging.getLogger(__name__)


class OpenTablePlatform(BasePlatform):
    PLATFORM_NAME = "opentable"
    _API_BASE = "https://www.opentable.com"
    _AVAIL_ENDPOINT = "/dapi/fe/gql"

    def __init__(self, user_profile: UserProfile, **kwargs: Any) -> None:
        super().__init__(user_profile, **kwargs)
        self._session_token: Optional[str] = user_profile.opentable_session_token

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
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Content-Type": "application/json",
            "Origin": "https://www.opentable.com",
            "Referer": "https://www.opentable.com/",
        }
        if self._session_token:
            headers["OT-Agent-Id"] = self._session_token
        return headers

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------

    async def authenticate(self) -> bool:
        if not self._session_token:
            logger.warning(
                "No opentable_session_token provided. "
                "Copy OT-Agent-Id from opentable.com dev-tools."
            )
            return False
        return True

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    async def get_availability(
        self, target: ReservationTarget, date: str
    ) -> List[AvailableSlot]:
        pref_time = target.time_preferences.preferred_times[0]
        params = {
            "restaurantId": target.restaurant_id,
            "covers": str(target.party_size),
            "dateTime": f"{date}T{pref_time}:00",
        }
        try:
            async with self._session.get(
                f"{self._API_BASE}/restaurant/profile/{target.restaurant_id}/availability",
                params=params,
                headers=self._default_headers(),
            ) as resp:
                if resp.status != 200:
                    logger.warning("OpenTable availability HTTP %s for %s", resp.status, date)
                    return []
                data = await resp.json()
                return self._parse_availability(data, date, target.party_size)
        except Exception as exc:
            logger.error("OpenTable availability error: %s", exc)
            return []

    def _parse_availability(
        self, data: Dict[str, Any], date: str, party_size: int
    ) -> List[AvailableSlot]:
        slots: List[AvailableSlot] = []
        try:
            time_slots = data.get("timeSlots", data.get("availability", []))
            for raw in time_slots:
                time_str: str = raw.get("time", "")
                # Normalise to HH:MM
                if "T" in time_str:
                    time_str = time_str.split("T")[-1][:5]
                elif len(time_str) > 5:
                    time_str = time_str[:5]
                if time_str:
                    slots.append(
                        AvailableSlot(
                            slot_id=str(
                                raw.get("hashCode", raw.get("slotAvailabilityToken", raw.get("id", "")))
                            ),
                            date=date,
                            time=time_str,
                            party_size=party_size,
                            slot_type=raw.get("seatingSectionDisplayName", "Standard"),
                            raw_data=raw,
                        )
                    )
        except Exception as exc:
            logger.error("OpenTable parse error: %s", exc)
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
            platform=Platform.OPENTABLE,
            date=slot.date,
            time=slot.time,
            party_size=target.party_size,
        )

        if not self._session_token:
            result.error = "No opentable_session_token — cannot book"
            return result

        payload = {
            "restaurantId": int(target.restaurant_id),
            "covers": target.party_size,
            "dateTime": f"{slot.date}T{slot.time}:00",
            "reservationToken": slot.slot_id,
            "firstName": self.user.first_name,
            "lastName": self.user.last_name,
            "email": self.user.email,
            "phone": self.user.phone,
            "specialRequest": target.notes,
        }

        try:
            async with self._session.post(
                f"{self._API_BASE}/reservation/create",
                json=payload,
                headers=self._default_headers(),
            ) as resp:
                data = await resp.json()
                if resp.status in (200, 201) and data.get("reservationId"):
                    result.success = True
                    result.confirmation_number = str(data["reservationId"])
                    result.raw_response = data
                else:
                    result.error = data.get("message", data.get("error", f"HTTP {resp.status}"))
        except Exception as exc:
            result.error = str(exc)

        return result
