"""How alerts are sent: email (SMTP) and/or Telegram. Who gets them: app/services/alert_routing.py.

Alerts deliberately do NOT go over WhatsApp: a business-initiated WhatsApp
message to the salesperson would need a paid template (proposal Section 3c).
"""

from __future__ import annotations

import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from functools import lru_cache
from typing import Protocol

import httpx

from app.config import get_settings


class AlertSendError(RuntimeError):
    pass


class AlertSender(Protocol):
    name: str  # the channel: "email" | "telegram"

    def send(self, address: str, title: str, body: str) -> None: ...


class EmailAlertSender:
    """SMTP server from .env; the address is each recipient's (Week 9)."""

    name = "email"

    def __init__(
        self, host: str, port: int, username: str, password: str, starttls: bool, sender: str
    ) -> None:
        if not host:
            raise ValueError("SMTP_HOST is required for email alerts")
        self.host, self.port, self.username, self.password = host, port, username, password
        self.starttls, self.sender = starttls, sender or username

    def send(self, address: str, title: str, body: str) -> None:
        msg = EmailMessage()
        msg["Subject"] = title
        msg["From"] = self.sender
        msg["To"] = address
        msg.set_content(body)
        try:
            with smtplib.SMTP(self.host, self.port, timeout=20) as smtp:
                if self.starttls:
                    smtp.starttls()
                if self.username:
                    smtp.login(self.username, self.password)
                smtp.send_message(msg)
        except (OSError, smtplib.SMTPException) as exc:
            raise AlertSendError(f"email: {exc}") from exc


class TelegramAlertSender:
    """The bot from .env; the chat is each recipient's (Week 9)."""

    name = "telegram"

    def __init__(self, base_url: str, bot_token: str, transport: httpx.BaseTransport | None = None) -> None:
        if not bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN is required for Telegram alerts")
        self._url = f"{base_url.rstrip('/')}/bot{bot_token}/sendMessage"
        self._http = httpx.Client(timeout=20, transport=transport)

    def send(self, address: str, title: str, body: str) -> None:
        try:
            resp = self._http.post(
                self._url,
                json={"chat_id": address, "text": f"{title}\n\n{body}", "disable_web_page_preview": True},
            )
        except httpx.HTTPError as exc:
            raise AlertSendError(f"telegram: {exc}") from exc
        if resp.status_code != 200 or not resp.json().get("ok"):
            raise AlertSendError(f"telegram: {resp.status_code} {resp.text[:200]}")


@dataclass
class FakeAlertSender:
    name: str
    sent: list[tuple[str, str, str]] = field(default_factory=list)  # (address, title, body)
    fail: bool = False

    def send(self, address: str, title: str, body: str) -> None:
        if self.fail:
            raise AlertSendError(f"{self.name}: simulated failure")
        self.sent.append((address, title, body))


@lru_cache
def get_alert_senders() -> dict[str, AlertSender]:
    """The channels that can send in ALERTS_MODE=live, by name; empty in log mode.

    Email needs SMTP_HOST, Telegram needs TELEGRAM_BOT_TOKEN, and each must be in
    ALERT_CHANNELS. The addresses come from each person's alert settings and,
    for the shop, ALERT_EMAIL_TO / TELEGRAM_CHAT_ID.
    """
    s = get_settings()
    if s.alerts_mode != "live":
        return {}
    senders: dict[str, AlertSender] = {}
    if "email" in s.alert_channels and s.smtp_host:
        senders["email"] = EmailAlertSender(
            s.smtp_host, s.smtp_port, s.smtp_username, s.smtp_password, s.smtp_starttls, s.alert_email_from
        )
    if "telegram" in s.alert_channels and s.telegram_bot_token:
        senders["telegram"] = TelegramAlertSender(s.telegram_api_base_url, s.telegram_bot_token)
    return senders


def channels_available() -> tuple[str, ...]:
    """Channels alerts are planned on. In log mode every channel (written to the log, nothing sent),
    so the routing can be checked before going live."""
    if get_settings().alerts_mode != "live":
        return ("email", "telegram")
    return tuple(get_alert_senders())
