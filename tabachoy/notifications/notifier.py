"""
Multi-channel notification system.

Supported channels:
  - console   — rich-formatted terminal output (always active)
  - sms       — Twilio SMS
  - email     — SMTP (Gmail, SendGrid, etc.)
  - webhook   — Discord / Slack compatible webhook
  - pushover  — Pushover push notification service

All channels are dispatched concurrently via asyncio.gather.
Individual channel failures are caught and logged without affecting others.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import aiohttp

from tabachoy.models import BookingResult, NotificationChannel, NotificationConfig
from tabachoy.utils import logger as log

notif_logger = logging.getLogger(__name__)


class Notifier:
    def __init__(self, config: NotificationConfig) -> None:
        self.config = config

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    async def notify(self, result: BookingResult) -> None:
        """Send the booking result through every configured channel."""
        # Console is handled by the engine's log_success / log_failure calls,
        # so we only dispatch async channels here.
        tasks = []
        for channel in self.config.channels:
            if channel == NotificationChannel.SMS:
                tasks.append(self._send_sms(result))
            elif channel == NotificationChannel.EMAIL:
                tasks.append(self._send_email(result))
            elif channel == NotificationChannel.WEBHOOK:
                tasks.append(self._send_webhook(result))
            elif channel == NotificationChannel.PUSHOVER:
                tasks.append(self._send_pushover(result))

        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for r in results:
                if isinstance(r, Exception):
                    notif_logger.warning("Notification channel error: %s", r)

    # ------------------------------------------------------------------
    # Message formatting
    # ------------------------------------------------------------------

    def _subject(self, result: BookingResult) -> str:
        status = "✅ Confirmed" if result.success else "❌ Failed"
        return f"{status}: {result.restaurant_name}"

    def _body(self, result: BookingResult) -> str:
        if result.success:
            return (
                f"✅ RESERVATION CONFIRMED\n"
                f"Restaurant   : {result.restaurant_name}\n"
                f"Date         : {result.date}\n"
                f"Time         : {result.time}\n"
                f"Party size   : {result.party_size}\n"
                f"Confirmation : {result.confirmation_number}\n"
                f"Platform     : {result.platform}\n"
                f"Latency      : {result.latency_ms:.0f} ms"
            )
        return (
            f"❌ RESERVATION FAILED\n"
            f"Restaurant : {result.restaurant_name}\n"
            f"Error      : {result.error}\n"
            f"Attempts   : {result.attempts}"
        )

    # ------------------------------------------------------------------
    # SMS (Twilio)
    # ------------------------------------------------------------------

    async def _send_sms(self, result: BookingResult) -> None:
        cfg = self.config
        if not all(
            [cfg.twilio_account_sid, cfg.twilio_auth_token, cfg.twilio_from_number, cfg.notify_phone]
        ):
            notif_logger.debug("SMS: incomplete Twilio config — skipping")
            return

        url = (
            f"https://api.twilio.com/2010-04-01/Accounts/"
            f"{cfg.twilio_account_sid}/Messages.json"
        )
        payload = {
            "From": cfg.twilio_from_number,
            "To": cfg.notify_phone,
            "Body": self._body(result),
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(
                url,
                data=payload,
                auth=aiohttp.BasicAuth(cfg.twilio_account_sid, cfg.twilio_auth_token),
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status == 201:
                    notif_logger.info("SMS sent to %s", cfg.notify_phone)
                else:
                    notif_logger.warning("SMS failed: HTTP %s", resp.status)

    # ------------------------------------------------------------------
    # Email (SMTP)
    # ------------------------------------------------------------------

    async def _send_email(self, result: BookingResult) -> None:
        cfg = self.config
        if not all([cfg.smtp_host, cfg.smtp_user, cfg.smtp_password, cfg.notify_email]):
            notif_logger.debug("Email: incomplete SMTP config — skipping")
            return

        msg = MIMEMultipart()
        msg["From"] = cfg.smtp_user
        msg["To"] = cfg.notify_email
        msg["Subject"] = self._subject(result)
        msg.attach(MIMEText(self._body(result), "plain"))

        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self._smtp_send, msg)

    def _smtp_send(self, msg: MIMEMultipart) -> None:
        cfg = self.config
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(cfg.smtp_user, cfg.smtp_password)
            server.send_message(msg)
        notif_logger.info("Email sent to %s", cfg.notify_email)

    # ------------------------------------------------------------------
    # Webhook (Discord / Slack)
    # ------------------------------------------------------------------

    async def _send_webhook(self, result: BookingResult) -> None:
        if not self.config.webhook_url:
            return

        # Discord uses "content"; Slack uses "text"
        payload = {
            "content": self._body(result),
            "text": self._body(result),
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(
                self.config.webhook_url,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status in (200, 204):
                    notif_logger.info("Webhook notification delivered")
                else:
                    notif_logger.warning("Webhook failed: HTTP %s", resp.status)

    # ------------------------------------------------------------------
    # Pushover
    # ------------------------------------------------------------------

    async def _send_pushover(self, result: BookingResult) -> None:
        cfg = self.config
        if not all([cfg.pushover_token, cfg.pushover_user]):
            notif_logger.debug("Pushover: incomplete config — skipping")
            return

        payload = {
            "token": cfg.pushover_token,
            "user": cfg.pushover_user,
            "title": self._subject(result),
            "message": self._body(result),
            "priority": 1 if result.success else 0,
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://api.pushover.net/1/messages.json",
                data=payload,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status == 200:
                    notif_logger.info("Pushover notification sent")
                else:
                    notif_logger.warning("Pushover failed: HTTP %s", resp.status)
