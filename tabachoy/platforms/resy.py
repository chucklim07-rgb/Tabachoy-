"""
Resy platform integration.

Uses Resy's mobile-app JSON API (same endpoints used by resy.com and iOS app).
The public API key is embedded in the Resy web/iOS app and is widely documented.

Authentication flow
-------------------
1. Supply ``resy_auth_token`` in UserProfile (copy the ``X-Resy-Auth-Token``
   header from any authenticated resy.com browser request in dev-tools).
2. Optionally supply ``resy_payment_method_id`` for automatic payment.

Booking flow
------------
GET  /4/find        → list of available slot objects
POST /3/details     → exchange config_id → book_token
POST /3/book        → finalize reservation using book_token
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from tabachoy.models import AvailableSlot, BookingResult, Platform, ReservationTarget, UserProfile
from tabachoy.platforms.base import BasePlatform

logger = logging.getLogger(__name__)


class ResyPlatform(BasePlatform):
    PLATFORM_NAME = "resy"
    _API_BASE = "https://api.resy.com"
    # Public API key bundled with the Resy web/iOS app
    _API_KEY = "VbWk7s3L4KiK5fzlO7JD3Q5EYolJI7n5"

    def __init__(self, user_profile: UserProfile, **kwargs: Any) -> None:
        super().__init__(user_profile, **kwargs)
        self._auth_token: Optional[str] = user_profile.resy_auth_token
        self._payment_id: Optional[str] = user_profile.resy_payment_method_id

    # ------------------------------------------------------------------
    # Headers
    # ------------------------------------------------------------------

    def _default_headers(self) -> dict:
        headers = {
            "Authorization": f'ResyAPI api_key="{self._API_KEY}"',
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://resy.com",
            "Referer": "https://resy.com/",
            "X-Origin": "https://resy.com",
        }
        if self._auth_token:
            headers["X-Resy-Auth-Token"] = self._auth_token
            headers["X-Resy-Universal-Auth"] = self._auth_token
        return headers

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------

    async def authenticate(self) -> bool:
        if self._auth_token:
            return True
        logger.warning(
            "No resy_auth_token provided. "
            "Copy X-Resy-Auth-Token from resy.com browser dev-tools."
        )
        return False

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    async def get_availability(
        self, target: ReservationTarget, date: str
    ) -> List[AvailableSlot]:
        """GET /4/find — returns open time-slots for a venue on a date."""
        params = {
            "lat": "0",
            "long": "0",
            "day": date,
            "party_size": str(target.party_size),
            "venue_id": target.restaurant_id,
        }
        try:
            async with self._session.get(
                f"{self._API_BASE}/4/find",
                params=params,
                headers=self._default_headers(),
            ) as resp:
                if resp.status != 200:
                    logger.warning("Resy /4/find HTTP %s for %s", resp.status, date)
                    return []
                data = await resp.json()
                return self._parse_availability(data, date)
        except Exception as exc:
            logger.error("Resy availability error: %s", exc)
            return []

    def _parse_availability(
        self, data: Dict[str, Any], date: str
    ) -> List[AvailableSlot]:
        slots: List[AvailableSlot] = []
        try:
            venues = data.get("results", {}).get("venues", [])
            for venue in venues:
                for raw in venue.get("slots", []):
                    start: str = raw.get("date", {}).get("start", "")
                    # start format: "2026-04-15 19:00:00"
                    slot_date = start[:10] if start else date
                    slot_time = start[11:16] if len(start) >= 16 else ""
                    config = raw.get("config", {})
                    if slot_time:
                        slots.append(
                            AvailableSlot(
                                slot_id=str(raw.get("id", "")),
                                date=slot_date,
                                time=slot_time,
                                party_size=raw.get("size", {}).get("covers", 0),
                                config_id=str(config.get("id", "")),
                                slot_type=config.get("type", "Standard"),
                                raw_data=raw,
                            )
                        )
        except Exception as exc:
            logger.error("Resy parse error: %s", exc)
        return slots

    # ------------------------------------------------------------------
    # Booking
    # ------------------------------------------------------------------

    async def _get_book_token(
        self, config_id: str, date: str, party_size: int
    ) -> Optional[str]:
        """POST /3/details — exchange config_id for a one-time book_token."""
        payload = {
            "config_id": config_id,
            "day": date,
            "party_size": str(party_size),
        }
        try:
            async with self._session.post(
                f"{self._API_BASE}/3/details",
                data=payload,
                headers=self._default_headers(),
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
                return data.get("book_token", {}).get("value")
        except Exception as exc:
            logger.error("Resy /3/details error: %s", exc)
            return None

    async def book_slot(
        self, target: ReservationTarget, slot: AvailableSlot
    ) -> BookingResult:
        """POST /3/book — finalise the reservation."""
        result = BookingResult(
            success=False,
            target_id=target.id,
            restaurant_name=target.restaurant_name,
            platform=Platform.RESY,
            date=slot.date,
            time=slot.time,
            party_size=target.party_size,
        )

        if not self._auth_token:
            result.error = "No resy_auth_token — cannot book"
            return result

        book_token = await self._get_book_token(
            slot.config_id or "", slot.date, target.party_size
        )
        if not book_token:
            result.error = "Failed to obtain Resy book_token"
            return result

        payment_struct = (
            f'{{"id":{self._payment_id}}}' if self._payment_id else '{"id":null}'
        )
        payload = {
            "book_token": book_token,
            "struct_payment_method": payment_struct,
            "source_id": "resy.com-venue-details",
        }

        try:
            async with self._session.post(
                f"{self._API_BASE}/3/book",
                data=payload,
                headers=self._default_headers(),
            ) as resp:
                data = await resp.json()
                if resp.status in (200, 201):
                    result.success = True
                    result.confirmation_number = data.get(
                        "resy_token", data.get("reservation_id", "")
                    )
                    result.booking_token = book_token
                    result.raw_response = data
                else:
                    result.error = data.get("msg", f"HTTP {resp.status}")
        except Exception as exc:
            result.error = str(exc)

        return result
