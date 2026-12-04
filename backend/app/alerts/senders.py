"""How alerts are sent: email (SMTP), Telegram, and (Week 12) push notifications to the team's
phones and computers. Who gets them: app/services/alert_routing.py.

Alerts deliberately do NOT go over WhatsApp: a business-initiated WhatsApp
message to the salesperson would need a paid template (proposal Section 3c).
"""

from __future__ import annotations

import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from functools import lru_cache
from typing import Any, Protocol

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


class PushAlertSender:
    """Notifications on the devices people turned them on for (Week 12, D-066).

    The address is a push_subscriptions row. A device that unsubscribed (the push
    service answers 404/410) is forgotten. Push reaches only the team's own devices,
    so it also works in ALERTS_MODE=log (nothing goes to an outside address).
    """

    name = "push"

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport

    def send(self, address: str, title: str, body: str) -> None:
        """On its own (the "send me a test" button)."""
        from app.db.session import session_scope

        with session_scope() as s:
            error = self.send_in(s, address, title, body)
        if error:
            raise AlertSendError(error)

    def send_in(self, session: Any, address: str, title: str, body: str) -> str | None:
        """Within the caller's transaction (alert delivery). Returns the error, or None when sent.

        Never raises for a failed send, so forgetting an unsubscribed device is not rolled back.
        """
        from app.alerts import webpush
        from app.db.base import utcnow
        from app.db.models import PushSubscription

        sub = session.get(PushSubscription, address)
        if sub is None:
            return "push: the device is no longer subscribed"
        keys = webpush.vapid_keys(session)
        result = webpush.send(
            keys, sub.endpoint, sub.p256dh, sub.auth, push_message(title, body), self._transport
        )
        if result.ok:
            sub.last_ok_at, sub.last_error = utcnow(), None
            return None
        if result.gone:
            session.delete(sub)
        else:
            sub.last_error = result.detail
        session.flush()
        return f"push: {result.detail}"


def push_message(title: str, body: str) -> dict[str, str]:
    """What the notification shows, and where tapping it goes."""
    url = "/alerts"
    lines = []
    for line in body.splitlines():
        if line.startswith("Open: "):
            path = "/" + line.removeprefix("Open: ").split("://", 1)[-1].split("/", 1)[-1]
            url = path if path.startswith("/leads/") else url
        elif line.strip():
            lines.append(line.strip())
    if title.startswith("⚙️"):
        url = "/settings/system"
    return {"title": title, "body": "\n".join(lines[:3])[:240], "url": url}


@lru_cache
def get_alert_senders() -> dict[str, AlertSender]:
    """The channels that can send in ALERTS_MODE=live, by name; empty in log mode.

    Email needs SMTP_HOST, Telegram needs TELEGRAM_BOT_TOKEN, and each must be in
    ALERT_CHANNELS. The addresses come from each person's alert settings and,
    for the shop, ALERT_EMAIL_TO / TELEGRAM_CHAT_ID.
    """
    s = get_settings()
    if s.alerts_mode != "live":
        return {"push": PushAlertSender()}  # the team's own devices only (Week 12)
    senders: dict[str, AlertSender] = {"push": PushAlertSender()}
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
        return ("email", "telegram", "push")
    return tuple(get_alert_senders())
