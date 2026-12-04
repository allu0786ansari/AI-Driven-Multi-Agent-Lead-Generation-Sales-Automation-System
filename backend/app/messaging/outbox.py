"""Outbox delivery: sends `queued` messages after the agent's transaction committed.

Why an outbox: if an agent sent directly and a later step failed, the event
would be retried and the customer would get the message twice. Here the
message row is created atomically with the agent's other changes, and sending
happens afterwards, exactly once:

  queued --claim--> sending --API ok--> sent (then delivered/read via status webhooks)
                            --transient error--> queued again (backoff), up to OUTBOX_MAX_ATTEMPTS
                            --permanent error--> failed

A message left in `sending` (server stopped mid-call) is NOT re-sent - the
customer may already have it - and is marked failed after 10 minutes so it
shows up for a human to check.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.alerts.notify import notify_failed
from app.config import get_settings
from app.db.base import utcnow
from app.db.enums import DeliveryStatus, Direction, Sender
from app.db.models import Lead, LeadActivity, Message
from app.db.session import session_scope
from app.integrations.errors import ExternalAPIError
from app.messaging.channels import channel_for

log = logging.getLogger(__name__)

STUCK_SENDING_AFTER = timedelta(minutes=10)


def _claim(limit: int) -> list[str]:
    now = utcnow()
    with session_scope() as s:
        ids = s.scalars(
            select(Message.message_id)
            .where(
                Message.direction == Direction.OUTBOUND,
                Message.delivery_status == DeliveryStatus.QUEUED,
                Message.next_attempt_at <= now,
            )
            .order_by(Message.timestamp)
            .limit(limit)
        ).all()
        claimed = []
        for mid in ids:
            res = s.execute(
                update(Message)
                .where(Message.message_id == mid, Message.delivery_status == DeliveryStatus.QUEUED)
                .values(delivery_status=DeliveryStatus.SENDING, next_attempt_at=now)
            )
            if res.rowcount:
                claimed.append(mid)
        return claimed


def _fail_stuck() -> int:
    cutoff = utcnow() - STUCK_SENDING_AFTER
    failed = 0
    with session_scope() as s:
        stuck = s.scalars(
            select(Message).where(
                Message.delivery_status == DeliveryStatus.SENDING, Message.next_attempt_at <= cutoff
            )
        ).all()
        for msg in stuck:
            res = s.execute(  # conditional, in case another worker got there first
                update(Message)
                .where(
                    Message.message_id == msg.message_id, Message.delivery_status == DeliveryStatus.SENDING
                )
                .values(
                    delivery_status=DeliveryStatus.FAILED,
                    error="Delivery outcome unknown: server stopped during sending. Check before resending.",
                )
            )
            if res.rowcount:
                s.refresh(msg)
                notify_failed(s, msg, s.get(Lead, msg.lead_id))
                failed += 1
    return failed


def _person_took_over_since(session: Session, lead: Lead, msg: Message) -> bool:
    """A person took the conversation over after this automatic message was decided (D-055).

    The assistant's own hand-off ("a team member will reply") sets the takeover too, but records
    no takeover activity, so its last message still goes out.
    """
    if not lead.is_human_takeover:
        return False
    return (
        session.scalar(
            select(LeadActivity.activity_id)
            .where(
                LeadActivity.lead_id == lead.lead_id,
                LeadActivity.kind == "takeover",
                LeadActivity.created_at >= msg.timestamp,
            )
            .limit(1)
        )
        is not None
    )


def _send_one(message_id: str) -> str:
    settings = get_settings()
    with session_scope() as s:
        msg = s.get(Message, message_id)
        lead = s.get(Lead, msg.lead_id)
        if msg.sender in (Sender.AGENT, Sender.NURTURE) and _person_took_over_since(s, lead, msg):
            # Decided before a person took over (D-055): the person is answering now.
            msg.delivery_status = DeliveryStatus.FAILED
            msg.error = "cancelled: a person took over the conversation before it was sent"
            log.info("automatic message cancelled: human takeover", extra={"lead_id": lead.lead_id})
            return "cancelled"
        msg.attempts += 1
        channel = channel_for(msg.channel)
        try:
            if channel is None:
                raise ValueError(f"no sender for channel {msg.channel}")
            delivery = channel.deliver(msg, lead)
        except ExternalAPIError as exc:
            msg.error = str(exc)[:2000]
            if exc.transient and msg.attempts < settings.outbox_max_attempts:
                msg.delivery_status = DeliveryStatus.QUEUED
                msg.next_attempt_at = utcnow() + timedelta(
                    seconds=settings.outbox_backoff_seconds * 2 ** (msg.attempts - 1)
                )
            else:
                msg.delivery_status = DeliveryStatus.FAILED
                notify_failed(s, msg, lead)
            log.warning("message send failed", extra={"status": msg.delivery_status, "code": exc.code})
            return msg.delivery_status
        except Exception as exc:  # noqa: BLE001 - unexpected bug: fail visibly, never resend blindly
            msg.delivery_status = DeliveryStatus.FAILED
            msg.error = f"{type(exc).__name__}: {exc}"[:2000]
            notify_failed(s, msg, lead)
            log.exception("message send crashed")
            return msg.delivery_status
        msg.platform_message_id = delivery.platform_message_id
        channel.link_recipient(lead, delivery.recipient_id)
        msg.delivery_status = DeliveryStatus.SENT
        msg.sent_at = utcnow()
        msg.error = None
        log.info(
            "message sent",
            extra={"lead_id": lead.lead_id, "channel": msg.channel, "kind": (msg.payload or {}).get("type")},
        )
        return msg.delivery_status


def deliver_pending(limit: int = 50) -> dict[str, int]:
    """Send all due queued messages once. Returns counts per resulting status."""
    counts: dict[str, int] = {}
    stuck = _fail_stuck()
    if stuck:
        counts["failed_stuck"] = stuck
    for mid in _claim(limit):
        status = _send_one(mid)
        counts[status] = counts.get(status, 0) + 1
    return counts
