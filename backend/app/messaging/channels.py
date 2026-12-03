"""Messaging channels behind one interface (Week 9, D-051).

Each channel knows three things about itself:

  plan()          - may this message go out now, and as what? (window rules,
                    templates, comment replies, price category and cost)
  deliver()       - call the platform's API for a queued message
  reply_option()  - what a salesperson may send on it right now (lead page)

The Send Gate keeps the rules every channel shares (idempotency, opt-out,
takeover, guardrails) and asks the lead's channel for the rest; the outbox asks
it to deliver. A new channel (e.g. SMS) is a new subclass registered in
CHANNELS, with no change to the Send Gate, the outbox or the lead page.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.enums import Channel, Direction, PricingCategory
from app.db.models import Lead, Message
from app.integrations.factory import get_meta_messaging, get_whatsapp_sender
from app.messaging.content import Decision, OutboundContent
from app.services.business_settings import MESSAGING, RATES

FREE_ENTRY_WINDOW = timedelta(hours=72)
CTWA_REPLY_DEADLINE = timedelta(hours=24)
SERVICE_WINDOW = timedelta(hours=24)
DM_WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class Plan:
    """The channel allows the message: what to store in the outbox."""

    payload: dict[str, Any]
    category: PricingCategory
    cost: Decimal
    preview: str | None


@dataclass(frozen=True)
class Refusal:
    """The channel does not allow it now. `decision` is BLOCKED or NEEDS_TEMPLATE."""

    decision: Decision
    reason: str


@dataclass(frozen=True)
class Delivery:
    platform_message_id: str
    recipient_id: str | None = None  # a private reply tells us the commenter's messaging ID


@dataclass
class ReplyOption:
    channel: str
    free_text: bool  # can type a normal message now
    templates: bool  # can send an approved WhatsApp template
    open_until: datetime | None
    reason: str  # why free text is not possible (empty when it is)
    label: str = field(default="")


def last_inbound_at(session: Session, lead: Lead, channel: Channel) -> datetime | None:
    """The customer's latest message on this channel (a comment does not count: it opens no DM window)."""
    return session.scalar(
        select(Message.timestamp)
        .where(
            Message.lead_id == lead.lead_id,
            Message.channel == channel,
            Message.direction == Direction.INBOUND,
            Message.media_type != "comment",
        )
        .order_by(Message.timestamp.desc())
        .limit(1)
    )


def _open(until: datetime | None, now: datetime) -> bool:
    return until is not None and until > now


class MessagingChannel(ABC):
    """One way of reaching a customer."""

    channel: Channel
    label: str

    def _blocked(self, reason: str) -> Refusal:
        return Refusal(Decision.BLOCKED, reason)

    def _needs_template(self, reason: str) -> Refusal:
        return Refusal(Decision.NEEDS_TEMPLATE, reason)

    @abstractmethod
    def reachable(self, lead: Lead) -> bool:
        """We have an address for the customer on this channel."""

    @abstractmethod
    def plan(self, session: Session, lead: Lead, content: OutboundContent, now: datetime) -> Plan | Refusal:
        """Channel rules for one outgoing message. May note on the lead what sending it opens."""

    @abstractmethod
    def deliver(self, message: Message, lead: Lead) -> Delivery:
        """Send a queued message. Raises ExternalAPIError (transient or not)."""

    @abstractmethod
    def reply_option(self, session: Session, lead: Lead, now: datetime, opted_out: str) -> ReplyOption:
        """What a salesperson may send now. `opted_out`: the reason text when the customer opted out."""

    def link_recipient(self, lead: Lead, recipient_id: str | None) -> None:  # noqa: B027 - optional hook
        """Keep an ID the platform returned on delivery, if this channel has one."""


class WhatsAppChannel(MessagingChannel):
    """WhatsApp Business: free text inside the 24-hour window, approved templates outside it.

    Paid per delivered message (rate card in Settings), except inside the 72-hour
    free entry window that opens when we answer a Click-to-WhatsApp ad within 24 hours.
    """

    channel = Channel.WHATSAPP
    label = "WhatsApp"

    def reachable(self, lead: Lead) -> bool:
        return bool(lead.contact_phone)

    def plan(self, session: Session, lead: Lead, content: OutboundContent, now: datetime) -> Plan | Refusal:
        if content.private_reply_to or content.public_reply_to:
            return self._blocked("comment replies are only for Instagram/Messenger")
        if not lead.contact_phone:
            return self._blocked("lead has no WhatsApp number")

        free_entry = _open(lead.free_entry_window_expires_at, now)
        if content.is_template:
            if content.template_category == PricingCategory.MARKETING and not lead.whatsapp_opt_in:
                return self._blocked("no WhatsApp opt-in for a marketing template")
            category = PricingCategory.FREE_ENTRY if free_entry else content.template_category
            language = content.language or MESSAGING.load(session, lead.business_id).template_language
            payload = {
                "type": "template",
                "name": content.template_name,
                "language": language,
                "params": list(content.template_params),
            }
            preview = f"[template {content.template_name}] " + " | ".join(content.template_params)
        else:
            if not _open(lead.service_window_expires_at, now):
                return self._needs_template("24-hour service window is closed")
            opens_free_entry = (
                not free_entry
                and lead.ctwa_message_at is not None
                and now - lead.ctwa_message_at <= CTWA_REPLY_DEADLINE
                and lead.free_entry_window_expires_at is None
            )
            if opens_free_entry:
                lead.free_entry_window_expires_at = now + FREE_ENTRY_WINDOW
                free_entry = True
            category = PricingCategory.FREE_ENTRY if free_entry else PricingCategory.SERVICE
            payload = {"type": "text"}
            preview = content.text

        cost = (
            Decimal("0")
            if category == PricingCategory.FREE_ENTRY
            else RATES.load(session, lead.business_id).rate(category)
        )
        return Plan(payload, category, cost, preview)

    def deliver(self, message: Message, lead: Lead) -> Delivery:
        payload = message.payload or {}
        sender = get_whatsapp_sender()
        if payload.get("type") == "template":
            receipt = sender.send_template(
                lead.contact_phone, payload["name"], payload["language"], payload.get("params", [])
            )
        else:
            receipt = sender.send_text(lead.contact_phone, message.text or "")
        return Delivery(receipt.platform_message_id)

    def reply_option(self, session: Session, lead: Lead, now: datetime, opted_out: str) -> ReplyOption:  # noqa: ARG002
        until = lead.service_window_expires_at
        open_ = _open(until, now)
        if opted_out:
            reason = opted_out
        elif open_:
            reason = ""
        elif lead.opted_out:
            reason = "More than 24 hours since their last WhatsApp message, and they opted out of templates."
        else:
            reason = "More than 24 hours since their last WhatsApp message. Send an approved template."
        return ReplyOption(
            self.channel, open_ and not opted_out, not lead.opted_out, until, reason, self.label
        )


class MetaDirectChannel(MessagingChannel):
    """Instagram and Messenger direct messages: no fee, no templates.

    DMs only within 24 hours of the customer's last message on the channel; one
    private reply per comment within 7 days of the comment; public replies under
    comments.
    """

    scoped_id_field: str

    def scoped_id(self, lead: Lead) -> str | None:
        return getattr(lead, self.scoped_id_field)

    def reachable(self, lead: Lead) -> bool:
        return bool(self.scoped_id(lead))

    def plan(self, session: Session, lead: Lead, content: OutboundContent, now: datetime) -> Plan | Refusal:
        if content.is_template:
            return self._blocked(f"templates are not available on {self.channel}")
        if content.private_reply_to:
            created = content.comment_created_at or now
            if now - created > timedelta(days=get_settings().private_reply_window_days):
                return self._blocked("private reply window (7 days after the comment) has passed")
            payload: dict[str, Any] = {"type": "private_reply", "comment_id": content.private_reply_to}
        elif content.public_reply_to:
            payload = {"type": "public_reply", "comment_id": content.public_reply_to}
        else:
            recipient = self.scoped_id(lead)
            if not recipient:
                return self._blocked(f"lead has no {self.channel} ID yet (they have not messaged us there)")
            last = last_inbound_at(session, lead, self.channel)
            if last is None or now - last > DM_WINDOW:
                return self._blocked(f"24-hour {self.channel} messaging window is closed")
            payload = {"type": "text", "recipient_id": recipient}
        return Plan(payload, PricingCategory.FREE, Decimal("0"), content.text)

    def deliver(self, message: Message, lead: Lead) -> Delivery:  # noqa: ARG002
        payload = message.payload or {}
        meta = get_meta_messaging()
        kind = payload.get("type")
        if kind == "private_reply":
            r = meta.send_private_reply(self.channel, payload["comment_id"], message.text or "")
            return Delivery(r.platform_message_id, r.recipient_id)
        if kind == "public_reply":
            return Delivery(meta.reply_publicly(self.channel, payload["comment_id"], message.text or ""))
        r = meta.send_dm(self.channel, payload["recipient_id"], message.text or "")
        return Delivery(r.platform_message_id, r.recipient_id)

    def reply_option(self, session: Session, lead: Lead, now: datetime, opted_out: str) -> ReplyOption:
        last = last_inbound_at(session, lead, self.channel)
        until = last + DM_WINDOW if last else None
        open_ = _open(until, now)
        reason = opted_out or (
            ""
            if open_
            else f"They haven't messaged you on {self.label} in the last 24 hours. "
            "You can reply after they write again."
        )
        return ReplyOption(self.channel, open_ and not opted_out, False, until, reason, self.label)

    def link_recipient(self, lead: Lead, recipient_id: str | None) -> None:
        if recipient_id and not self.scoped_id(lead):
            setattr(lead, self.scoped_id_field, recipient_id)


class InstagramChannel(MetaDirectChannel):
    channel = Channel.INSTAGRAM
    label = "Instagram"
    scoped_id_field = "instagram_scoped_id"


class MessengerChannel(MetaDirectChannel):
    channel = Channel.MESSENGER
    label = "Messenger"
    scoped_id_field = "messenger_scoped_id"


CHANNELS: dict[str, MessagingChannel] = {
    c.channel: c for c in (WhatsAppChannel(), InstagramChannel(), MessengerChannel())
}


def channel_for(channel: str) -> MessagingChannel | None:
    """The channel object, or None for a channel this system cannot send on."""
    return CHANNELS.get(channel)
