"""Who is sent each alert, and each person's own alert settings (Week 9, D-050).

The dashboard always shows alerts to whoever may see the lead (Week 8). This
module decides who ALSO gets them by email or Telegram:

  1. A lead someone owns -> its owner, plus the admins for the kinds listed in
     Settings -> Who gets alerts ("copy admins on ...").
  2. A lead nobody owns -> every active admin.
  2a. A system alert (Week 11: backups, repeated errors ...) -> every active admin,
      whatever kinds they chose: it is about the installation, not a lead.
  3. The shop's own address from .env (ALERT_EMAIL_TO / TELEGRAM_CHAT_ID) -> all
     alerts, only those about unowned leads, or none (Settings). It never gets
     "new lead for you", which is about one person.

Each person then filters by their own settings: email on/off (always to their
sign-in address), a Telegram chat, and which kinds. The same address never gets
the same alert twice.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from threading import Lock

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.alerts.senders import AlertSendError, channels_available, get_alert_senders
from app.config import get_settings
from app.db.enums import NotificationKind, Role
from app.db.models import AlertPreference, Lead, PushSubscription, User
from app.domain.audit import AuditAction
from app.domain.business_settings import ALERT_KINDS
from app.domain.errors import RuleViolation
from app.domain.principal import Principal
from app.services.audit import AuditService
from app.services.business_settings import ALERTS

TELEGRAM_CHAT = r"^(-?\d{1,20}|@[A-Za-z0-9_]{5,32})$"
SHOP_KINDS = (frozenset(ALERT_KINDS) - {NotificationKind.LEAD_ASSIGNED}) | {NotificationKind.SYSTEM}
TEST_INTERVAL_SECONDS = 30


class AlertPreferences(BaseModel):
    email_on: bool = True
    push_on: bool = True  # Week 12: on the phones and computers where notifications are turned on
    telegram_chat_id: str = Field(default="", max_length=64)
    kinds: list[NotificationKind] = Field(default_factory=lambda: list(ALERT_KINDS))

    @field_validator("telegram_chat_id")
    @classmethod
    def _chat(cls, v: str) -> str:
        v = v.strip()
        if v and not re.match(TELEGRAM_CHAT, v):
            raise ValueError("a Telegram chat ID is a number (e.g. 123456789) or @channel_name")
        return v

    @field_validator("kinds")
    @classmethod
    def _unique(cls, v: list[NotificationKind]) -> list[NotificationKind]:
        return [k for k in ALERT_KINDS if k in set(v)]


@dataclass(frozen=True)
class Recipient:
    user_id: str | None  # None = the shop's own address
    name: str
    channel: str  # email | telegram
    address: str


def preferences_of(session: Session, user_id: str) -> AlertPreferences:
    row = session.get(AlertPreference, user_id)
    if row is None:
        return AlertPreferences()
    return AlertPreferences(
        email_on=row.email_on, push_on=row.push_on, telegram_chat_id=row.telegram_chat_id, kinds=row.kinds
    )


class AlertRouter:
    """Plans the email / Telegram recipients of one alert."""

    def __init__(self, session: Session, business_id: str) -> None:
        self._session = session
        self._business_id = business_id
        self._routing = ALERTS.load(session, business_id)
        self._channels = set(channels_available())

    def _active(self, *where) -> list[User]:  # noqa: ANN002
        return list(
            self._session.scalars(
                select(User).where(User.business_id == self._business_id, User.is_active.is_(True), *where)
            )
        )

    def _devices(self, user_id: str) -> list[str]:
        mine = select(PushSubscription.subscription_id).where(PushSubscription.user_id == user_id)
        return list(self._session.scalars(mine))

    def owner(self, lead: Lead | None) -> User | None:
        """The lead's owner if still an active member (a lead whose owner left counts as unowned)."""
        owner = self._session.get(User, lead.assigned_user_id) if lead and lead.assigned_user_id else None
        return owner if owner is not None and owner.is_active else None

    def people(self, kind: str, lead: Lead | None) -> list[User]:
        """Rules 1 and 2: whose alert settings to apply."""
        owner = self.owner(lead)
        if owner is not None:
            people = [owner]
            if kind in self._routing.admins_copy:
                people += [a for a in self._active(User.role == Role.ADMIN) if a.user_id != owner.user_id]
            return people
        if kind == NotificationKind.LEAD_ASSIGNED:
            return []  # about the owner only (an owner who left gets nothing)
        return self._active(User.role == Role.ADMIN)

    def recipients(self, kind: str, lead: Lead | None) -> list[Recipient]:
        out: list[Recipient] = []
        seen: set[tuple[str, str]] = set()

        def add(r: Recipient) -> None:
            key = (r.channel, r.address.casefold())
            if r.channel in self._channels and r.address and key not in seen:
                seen.add(key)
                out.append(r)

        for person in self.people(kind, lead):
            prefs = preferences_of(self._session, person.user_id)
            if kind not in prefs.kinds and kind != NotificationKind.SYSTEM:  # system alerts can't be muted
                continue
            name = person.name or person.email
            if prefs.email_on:
                add(Recipient(person.user_id, name, "email", person.email))
            if prefs.telegram_chat_id:
                add(Recipient(person.user_id, name, "telegram", prefs.telegram_chat_id))
            if prefs.push_on:
                for device in self._devices(person.user_id):
                    add(Recipient(person.user_id, name, "push", device))

        owned = self.owner(lead) is not None
        mode = self._routing.shop_address
        if kind in SHOP_KINDS and (mode == "all" or (mode == "unowned" and not owned)):
            s = get_settings()
            add(Recipient(None, "Shop address", "email", s.alert_email_to))
            add(Recipient(None, "Shop address", "telegram", s.telegram_chat_id))
        return out


@dataclass(frozen=True)
class TestResult:
    channel: str
    address: str
    result: str  # sent | logged | failed | off
    error: str | None = None


class AlertPreferenceService:
    """A person's own alert settings and the "send me a test" button."""

    _last_test: dict[str, float] = {}  # noqa: RUF012 - per process, by user
    _lock = Lock()

    def __init__(self, session: Session, principal: Principal) -> None:
        self._session = session
        self._principal = principal

    def get(self) -> AlertPreferences:
        return preferences_of(self._session, self._principal.user_id)

    def save(self, prefs: AlertPreferences) -> AlertPreferences:
        row = self._session.get(AlertPreference, self._principal.user_id)
        if row is None:
            row = AlertPreference(user_id=self._principal.user_id, business_id=self._principal.business_id)
            self._session.add(row)
        before = self.get()
        row.email_on = prefs.email_on
        row.push_on = prefs.push_on
        row.telegram_chat_id = prefs.telegram_chat_id
        row.kinds = [str(k) for k in prefs.kinds]
        AuditService(self._session, self._principal).record(
            AuditAction.ALERT_PREFERENCES_CHANGED,
            target_type="user",
            target_id=self._principal.user_id,
            email_on=prefs.email_on,
            push_on=prefs.push_on,
            telegram=bool(prefs.telegram_chat_id),
            telegram_changed=before.telegram_chat_id != prefs.telegram_chat_id,
            kinds=[str(k) for k in prefs.kinds],
        )
        self._session.flush()
        return prefs

    def send_test(self) -> list[TestResult]:
        """Send a test alert now to this person's email and Telegram, as saved. At most once per 30 s."""
        with self._lock:
            now = time.monotonic()
            last = self._last_test.get(self._principal.user_id)
            if last is not None and now - last < TEST_INTERVAL_SECONDS:
                raise RuleViolation("Please wait half a minute before sending another test.")
            self._last_test[self._principal.user_id] = now
        prefs = self.get()
        live = get_settings().alerts_mode == "live"
        senders = get_alert_senders()
        title = "✅ Test alert from Lead desk"
        body = (
            f"Hi {self._principal.name or self._principal.email}, this is a test. "
            "Alerts about your leads will arrive here."
        )
        targets = [
            ("email", self._principal.email if prefs.email_on else ""),
            ("telegram", prefs.telegram_chat_id),
        ]
        devices = AlertRouter(self._session, self._principal.business_id)._devices(self._principal.user_id)
        # Week 12: one test per device with notifications on ("off" when there is none).
        targets += [("push", d) for d in devices] if prefs.push_on and devices else [("push", "")]
        results: list[TestResult] = []
        for channel, address in targets:
            if not address:
                results.append(TestResult(channel, "", "off"))
            elif not live and channel != "push":
                results.append(
                    TestResult(channel, address, "logged", "Alerts are in log mode (ALERTS_MODE=log).")
                )
            elif channel not in senders:
                results.append(
                    TestResult(channel, address, "failed", f"{channel} alerts are not set up in .env.")
                )
            else:
                try:
                    senders[channel].send(address, title, body)
                    results.append(TestResult(channel, address, "sent"))
                except AlertSendError as exc:
                    results.append(TestResult(channel, address, "failed", str(exc)[:300]))
        return results
