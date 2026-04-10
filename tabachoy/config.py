"""
Configuration loading.

Priority order:
  1. JSON config file (--config path)
  2. Environment variables (populated from .env via python-dotenv)

Call ``load_config()`` with an optional path to get a fully-validated
SystemConfig object ready to pass to ReservationAgent.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from tabachoy.models import (
    NotificationChannel,
    NotificationConfig,
    SystemConfig,
    UserProfile,
)

# Load .env file from cwd or project root if present
load_dotenv()


def load_config(path: Optional[str] = None) -> SystemConfig:
    """
    Load and validate a SystemConfig.

    If *path* is given and the file exists, it is parsed as JSON.
    Otherwise a minimal config is assembled from environment variables.
    """
    if path:
        file_path = Path(path)
        if not file_path.exists():
            raise FileNotFoundError(f"Config file not found: {path}")
        with open(file_path) as fh:
            data = json.load(fh)
        return SystemConfig(**data)

    return _config_from_env()


def _config_from_env() -> SystemConfig:
    """Build a SystemConfig purely from environment variables."""
    user = UserProfile(
        first_name=os.getenv("USER_FIRST_NAME", ""),
        last_name=os.getenv("USER_LAST_NAME", ""),
        email=os.getenv("USER_EMAIL", ""),
        phone=os.getenv("USER_PHONE", ""),
        resy_auth_token=os.getenv("RESY_AUTH_TOKEN") or None,
        resy_payment_method_id=os.getenv("RESY_PAYMENT_METHOD_ID") or None,
        opentable_session_token=os.getenv("OPENTABLE_SESSION_TOKEN") or None,
        tock_session_token=os.getenv("TOCK_SESSION_TOKEN") or None,
    )

    channels = [NotificationChannel.CONSOLE]
    if os.getenv("TWILIO_ACCOUNT_SID"):
        channels.append(NotificationChannel.SMS)
    if os.getenv("SMTP_HOST"):
        channels.append(NotificationChannel.EMAIL)
    if os.getenv("WEBHOOK_URL"):
        channels.append(NotificationChannel.WEBHOOK)
    if os.getenv("PUSHOVER_TOKEN"):
        channels.append(NotificationChannel.PUSHOVER)

    notifications = NotificationConfig(
        channels=channels,
        twilio_account_sid=os.getenv("TWILIO_ACCOUNT_SID") or None,
        twilio_auth_token=os.getenv("TWILIO_AUTH_TOKEN") or None,
        twilio_from_number=os.getenv("TWILIO_FROM_NUMBER") or None,
        notify_phone=os.getenv("NOTIFY_PHONE") or None,
        smtp_host=os.getenv("SMTP_HOST") or None,
        smtp_port=int(os.getenv("SMTP_PORT", "587")),
        smtp_user=os.getenv("SMTP_USER") or None,
        smtp_password=os.getenv("SMTP_PASSWORD") or None,
        notify_email=os.getenv("NOTIFY_EMAIL") or None,
        webhook_url=os.getenv("WEBHOOK_URL") or None,
        pushover_token=os.getenv("PUSHOVER_TOKEN") or None,
        pushover_user=os.getenv("PUSHOVER_USER") or None,
    )

    return SystemConfig(
        user_profile=user,
        targets=[],
        notifications=notifications,
    )


def write_example_config(output_path: str = "config.example.json") -> None:
    """Write a fully-annotated example config to *output_path*."""
    example = {
        "user_profile": {
            "first_name": "Jane",
            "last_name": "Smith",
            "email": "jane@example.com",
            "phone": "+15551234567",
            "resy_auth_token": "YOUR_RESY_AUTH_TOKEN",
            "resy_payment_method_id": "123456",
            "opentable_session_token": "YOUR_OT_SESSION_TOKEN",
            "tock_session_token": "YOUR_TOCK_BEARER_TOKEN",
        },
        "targets": [
            {
                "restaurant_name": "Carbone",
                "restaurant_id": "1505",
                "platform": "resy",
                "target_dates": ["2026-05-01", "2026-05-02", "2026-05-03"],
                "party_size": 2,
                "time_preferences": {
                    "preferred_times": ["19:00", "19:30", "20:00"],
                    "acceptable_window_minutes": 60,
                },
                "preferred_days": [4, 5],
                "priority": 1,
                "release_schedule": "7d@00:00",
                "parallel_attempts": 3,
                "max_retries": 5,
                "retry_interval_seconds": 0.5,
                "notes": "Anniversary dinner",
            },
            {
                "restaurant_name": "Alinea",
                "restaurant_id": "some-alinea-slug",
                "platform": "tock",
                "target_dates": ["2026-05-15"],
                "party_size": 4,
                "time_preferences": {
                    "preferred_times": ["18:00", "18:30"],
                    "acceptable_window_minutes": 30,
                },
                "priority": 2,
                "release_schedule": "30d@10:00",
                "parallel_attempts": 5,
                "max_retries": 10,
            },
        ],
        "notifications": {
            "channels": ["console", "sms", "webhook"],
            "twilio_account_sid": "AC...",
            "twilio_auth_token": "...",
            "twilio_from_number": "+15550001111",
            "notify_phone": "+15559998888",
            "webhook_url": "https://discord.com/api/webhooks/...",
        },
        "pre_release_poll_seconds": 5.0,
        "burst_poll_ms": 200.0,
        "burst_duration_seconds": 30.0,
        "auto_book": True,
        "max_parallel_sessions": 3,
        "respect_tos": True,
    }
    with open(output_path, "w") as fh:
        json.dump(example, fh, indent=2)
