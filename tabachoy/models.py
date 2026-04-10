"""Core data models for Tabachoy reservation automation."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class Platform(str, Enum):
    RESY = "resy"
    OPENTABLE = "opentable"
    TOCK = "tock"
    GENERIC = "generic"


class DayOfWeek(int, Enum):
    MONDAY = 0
    TUESDAY = 1
    WEDNESDAY = 2
    THURSDAY = 3
    FRIDAY = 4
    SATURDAY = 5
    SUNDAY = 6


class NotificationChannel(str, Enum):
    CONSOLE = "console"
    SMS = "sms"
    EMAIL = "email"
    WEBHOOK = "webhook"
    PUSHOVER = "pushover"


class UserProfile(BaseModel):
    """Personal details preloaded for instant form submission."""
    first_name: str
    last_name: str
    email: str
    phone: str
    # Platform-specific auth tokens (extract from browser dev tools)
    resy_auth_token: Optional[str] = None
    resy_payment_method_id: Optional[str] = None
    opentable_session_token: Optional[str] = None
    tock_session_token: Optional[str] = None


class TimeSlotPreference(BaseModel):
    """User's preferred reservation times with acceptable deviation window."""
    preferred_times: List[str] = Field(..., description="Times in HH:MM format")
    acceptable_window_minutes: int = Field(
        60, description="Max minutes from preferred time still considered acceptable"
    )

    @field_validator("preferred_times")
    @classmethod
    def validate_times(cls, v: List[str]) -> List[str]:
        for t in v:
            if not re.match(r"^\d{2}:\d{2}$", t):
                raise ValueError(f"Time '{t}' must be HH:MM format (e.g. '19:00')")
        return v


class ReservationTarget(BaseModel):
    """A single reservation goal with all strategy parameters."""
    id: str = Field(default_factory=lambda: str(uuid4()))
    restaurant_name: str
    restaurant_id: str = Field(..., description="Platform-specific restaurant ID or slug")
    platform: Platform
    target_dates: List[str] = Field(
        ..., description="Desired reservation dates in YYYY-MM-DD format"
    )
    party_size: int = Field(..., ge=1, le=20)
    time_preferences: TimeSlotPreference
    preferred_days: List[DayOfWeek] = Field(
        default_factory=list, description="If set, only book on these days of the week"
    )
    priority: int = Field(
        1, ge=1, le=10, description="1=highest priority (used when scheduling multiple targets)"
    )
    # Release timing
    release_schedule: Optional[str] = Field(
        None,
        description=(
            "When slots are released relative to the date. "
            "Format: '{N}d@{HH:MM}' e.g. '7d@00:00' = 7 days ahead at midnight UTC"
        ),
    )
    release_datetime: Optional[datetime] = Field(
        None, description="Absolute UTC datetime when slots become available"
    )
    # Booking strategy
    parallel_attempts: int = Field(
        3, ge=1, le=10, description="Simultaneous booking attempts at release time"
    )
    max_retries: int = Field(5, ge=0, le=30, description="Retries after initial burst fails")
    retry_interval_seconds: float = Field(0.5, ge=0.1, le=30.0)
    # Metadata
    notes: str = ""
    active: bool = True

    @field_validator("target_dates")
    @classmethod
    def validate_dates(cls, v: List[str]) -> List[str]:
        for d in v:
            try:
                datetime.strptime(d, "%Y-%m-%d")
            except ValueError:
                raise ValueError(f"Date '{d}' must be YYYY-MM-DD format")
        return v


class AvailableSlot(BaseModel):
    """A single open reservation slot returned by a platform."""
    slot_id: str
    date: str
    time: str  # HH:MM
    party_size: int
    config_id: Optional[str] = None   # Resy-specific config ID
    token: Optional[str] = None        # Pre-fetch booking token
    slot_type: Optional[str] = None    # e.g. "Indoor", "Bar", "Patio"
    raw_data: Dict[str, Any] = Field(default_factory=dict)


class BookingResult(BaseModel):
    """Outcome of a single booking attempt."""
    success: bool
    target_id: str
    restaurant_name: str
    platform: Optional[Platform] = None
    date: Optional[str] = None
    time: Optional[str] = None
    party_size: Optional[int] = None
    confirmation_number: Optional[str] = None
    booking_token: Optional[str] = None
    error: Optional[str] = None
    attempts: int = 0
    latency_ms: float = 0.0
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_response: Optional[Dict[str, Any]] = None


class NotificationConfig(BaseModel):
    """Multi-channel notification configuration."""
    channels: List[NotificationChannel] = Field(
        default_factory=lambda: [NotificationChannel.CONSOLE]
    )
    # Twilio SMS
    twilio_account_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None
    twilio_from_number: Optional[str] = None
    notify_phone: Optional[str] = None
    # Email (SMTP)
    smtp_host: Optional[str] = None
    smtp_port: int = 587
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    notify_email: Optional[str] = None
    # Webhook (Discord / Slack)
    webhook_url: Optional[str] = None
    # Pushover
    pushover_token: Optional[str] = None
    pushover_user: Optional[str] = None


class SystemConfig(BaseModel):
    """Top-level system configuration."""
    user_profile: UserProfile
    targets: List[ReservationTarget] = Field(default_factory=list)
    notifications: NotificationConfig = Field(default_factory=NotificationConfig)
    # Timing strategy
    pre_release_poll_seconds: float = Field(
        5.0, description="How often to poll before release window opens"
    )
    burst_poll_ms: float = Field(
        200.0, description="Poll interval in milliseconds during burst mode"
    )
    burst_duration_seconds: float = Field(
        30.0, description="How long to stay in burst mode after release"
    )
    # Behaviour
    auto_book: bool = Field(True, description="Book automatically without confirmation prompts")
    max_parallel_sessions: int = Field(3, ge=1, le=5)
    respect_tos: bool = Field(
        True, description="Enable human-like delays and rate limiting to avoid bans"
    )
