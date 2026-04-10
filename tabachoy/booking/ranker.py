"""
Slot ranking algorithm.

Scores each available slot by how close it is to the user's preferred times,
then filters out anything outside the acceptable deviation window.
Lower score = closer match = preferred.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from tabachoy.models import AvailableSlot, ReservationTarget, TimeSlotPreference


def _time_to_minutes(time_str: str) -> int:
    """Convert "HH:MM" to minutes since midnight. Returns 0 on bad input."""
    try:
        h, m = map(int, time_str.strip().split(":"))
        return h * 60 + m
    except Exception:
        return 0


def score_slot(slot: AvailableSlot, prefs: TimeSlotPreference) -> float:
    """
    Compute deviation score (minutes) from the nearest preferred time.
    Returns float('inf') if the slot is outside the acceptable window.
    """
    slot_mins = _time_to_minutes(slot.time)
    pref_mins = [_time_to_minutes(t) for t in prefs.preferred_times]

    if not pref_mins:
        return 0.0

    min_diff = min(abs(slot_mins - p) for p in pref_mins)

    if min_diff > prefs.acceptable_window_minutes:
        return float("inf")

    return float(min_diff)


def rank_slots(
    slots: List[AvailableSlot],
    target: ReservationTarget,
) -> List[AvailableSlot]:
    """
    Return slots sorted best-first, with unacceptable slots removed.

    Ranking criteria (in order):
    1. Deviation from nearest preferred time (minutes) — lower is better.
    2. Slots that exactly match a preferred time score 0.
    """
    scored: List[Tuple[float, AvailableSlot]] = [
        (score_slot(s, target.time_preferences), s) for s in slots
    ]
    acceptable = [(sc, s) for sc, s in scored if sc != float("inf")]
    acceptable.sort(key=lambda x: x[0])
    return [s for _, s in acceptable]


def select_best_slot(
    slots: List[AvailableSlot],
    target: ReservationTarget,
) -> Optional[AvailableSlot]:
    """Return the single best slot or None if nothing is acceptable."""
    ranked = rank_slots(slots, target)
    return ranked[0] if ranked else None
