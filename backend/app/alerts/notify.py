"""Salesperson alerts (spec 3.3: alerts.notify_salesperson).

`notify()` only writes a `notifications` row (inside the agent's transaction,
idempotent by key). `deliver_notifications()` runs in the worker after the
transaction commits and sends them - the same outbox pattern as messages, so
an alert is never lost and never sent twice for the same event.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.alerts.senders import AlertSendError, PushAlertSender, get_alert_senders
from app.config import get_settings
from app.db.base import utcnow
from app.db.enums import NotificationKind, NotificationStatus
from app.db.models import Lead, Message, Notification, NotificationDelivery
from app.db.session import session_scope
from app.qualify.agent import current_slots
from app.qualify.scoring import summarize
from app.services.alert_routing import AlertRouter

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
TITLES = {
    NotificationKind.HOT_LEAD: "🔥 Hot lead: {who}",
    NotificationKind.HANDOFF: "🙋 Needs a person: {who}",
    NotificationKind.CUSTOMER_REPLIED: "💬 {who} replied (you are handling this lead)",
    NotificationKind.MESSAGE_FAILED: "⚠️ Message not delivered: {who}",
    NotificationKind.LEAD_ASSIGNED: "📥 New lead for you: {who}",
}

_FAILED_WHAT = {
    "template": "WhatsApp template",
    "private_reply": "private reply to their comment",
    "text": "message",
}


def notify_failed(session: Session, message: Message, lead: Lead) -> Notification | None:
    """Tell the salesperson a message did not reach the customer (spec 3.1/3.2, Week 6).

    Raised once per message, whatever reported the failure (the API call, a
    send that never finished, or Meta's status webhook). Not for public replies
    under comments, nor for leads whose data was erased.
    """
    kind = (message.payload or {}).get("type") or "text"
    if kind == "public_reply" or lead.erased_at is not None:
        return None
    what = _FAILED_WHAT.get(kind, "message")
    if message.template_name:
        what = f'WhatsApp template "{message.template_name}"'
    reason = (
        f"The {what} could not be delivered: {message.error or 'no reason given'}. "
        "Check the conversation before sending it again."
    )
    return notify(session, lead, NotificationKind.MESSAGE_FAILED, reason, f"failed:{message.message_id}")


def _who(lead: Lead) -> str:
    contact = lead.contact_phone or (
        f"Instagram {lead.instagram_scoped_id}" if lead.instagram_scoped_id else "Messenger"
    )
    return f"{lead.name or 'Unknown'} ({contact})"


def build_body(lead: Lead, reason: str, last_message: str | None) -> str:
    lines = [
        reason,
        "",
        f"Score: {lead.qualification_score if lead.qualification_score is not None else '-'} ({lead.status})",
        f"Summary: {summarize(current_slots(lead))}",
        f"Source: {lead.source or '-'}" + (f" - {lead.source_detail}" if lead.source_detail else ""),
    ]
    if lead.score_rationale:
        lines.append(f"Why: {lead.score_rationale}")
    if last_message:
        lines.append(f'Last message: "{last_message[:300]}"')
    lines.append(f"Open: {get_settings().dashboard_url.rstrip('/')}/leads/{lead.lead_id}")
    return "\n".join(lines)


def notify(
    session: Session,
    lead: Lead,
    kind: NotificationKind,
    reason: str,
    idempotency_key: str,
    last_message: str | None = None,
    dashboard_only: bool = False,
) -> Notification:
    """`dashboard_only`: shown in the dashboard, never sent by email/Telegram.

    Otherwise the worker sends it to the people app/services/alert_routing.py picks (Week 9).
    """
    existing = session.scalar(select(Notification).where(Notification.idempotency_key == idempotency_key))
    if existing is not None:
        return existing
    note = Notification(
        business_id=lead.business_id,
        lead_id=lead.lead_id,
        kind=kind,
        title=TITLES[kind].format(who=_who(lead)),
        body=build_body(lead, reason, last_message),
        idempotency_key=idempotency_key,
        status=NotificationStatus.LOGGED if dashboard_only else NotificationStatus.QUEUED,
    )
    session.add(note)
    session.flush()
    return note


def deliver_notifications(limit: int = 20) -> dict[str, int]:
    counts: dict[str, int] = {}
    now = utcnow()
    with session_scope() as s:
        ids = s.scalars(
            select(Notification.notification_id)
            .where(Notification.status == NotificationStatus.QUEUED, Notification.next_attempt_at <= now)
            .order_by(Notification.created_at)
            .limit(limit)
        ).all()
    for nid in ids:
        status = _deliver_one(nid)
        counts[status] = counts.get(status, 0) + 1
    return counts


def _plan(session: Session, note: Notification) -> list[NotificationDelivery]:
    """Who gets this alert by email / Telegram (app/services/alert_routing.py), as delivery rows."""
    lead = session.get(Lead, note.lead_id) if note.lead_id else None
    rows = [
        NotificationDelivery(
            business_id=note.business_id,
            notification_id=note.notification_id,
            user_id=r.user_id,
            channel=r.channel,
            address=r.address,
        )
        for r in AlertRouter(session, note.business_id).recipients(note.kind, lead)
    ]
    session.add_all(rows)
    session.flush()
    return rows


def _deliver_one(notification_id: str) -> str:
    """Send one alert to each of its recipients that is due. Each recipient is retried on its own.

    The first time, the recipients are planned (an alert queued before the Week 9
    upgrade is planned the same way). Statuses: queued while any recipient is still
    to be tried; sent when at least one got it; logged in ALERTS_MODE=log or when
    nobody is to be sent it; failed when every recipient failed.
    """
    with session_scope() as s:
        # Claim: only one worker may send it.
        claimed = s.execute(
            update(Notification)
            .where(
                Notification.notification_id == notification_id,
                Notification.status == NotificationStatus.QUEUED,
            )
            .values(attempts=Notification.attempts + 1, next_attempt_at=utcnow() + timedelta(minutes=10))
        ).rowcount
    if not claimed:
        return "skipped"

    live = get_settings().alerts_mode == "live"
    senders = get_alert_senders()
    with session_scope() as s:
        note = s.get(Notification, notification_id)
        deliveries = list(
            s.scalars(
                select(NotificationDelivery).where(NotificationDelivery.notification_id == notification_id)
            )
        )
        if not deliveries:
            deliveries = _plan(s, note)
        now = utcnow()
        for d in deliveries:
            if d.status != NotificationStatus.QUEUED or d.next_attempt_at > now:
                continue
            d.attempts += 1
            if not live and d.channel != "push":  # push reaches only the team's own devices (Week 12)
                log.warning(
                    "ALERT to %s %s | %s | %s",
                    d.channel,
                    d.address,
                    note.title,
                    note.body.replace("\n", " | "),
                )
                d.status, d.sent_at = NotificationStatus.LOGGED, now
                continue
            sender = senders.get(d.channel)
            if sender is None:
                d.status, d.error = NotificationStatus.FAILED, f"{d.channel} alerts are not set up"
                continue
            try:
                if isinstance(sender, PushAlertSender):  # same transaction: no second writer (SQLite)
                    error = sender.send_in(s, d.address, note.title, note.body)
                    if error:
                        raise AlertSendError(error)
                else:
                    sender.send(d.address, note.title, note.body)
                d.status, d.sent_at, d.error = NotificationStatus.SENT, now, None
            except AlertSendError as exc:
                d.error = str(exc)[:1000]
                if d.attempts >= MAX_ATTEMPTS:
                    d.status = NotificationStatus.FAILED
                else:
                    d.next_attempt_at = now + timedelta(seconds=30 * 2 ** (d.attempts - 1))

        if not deliveries:
            log.warning("ALERT (nobody to send it to) %s", note.title)
        pending = [d for d in deliveries if d.status == NotificationStatus.QUEUED]
        sent = [d for d in deliveries if d.status == NotificationStatus.SENT]
        note.channels_sent = sorted({d.channel for d in sent})
        note.error = "; ".join(f"{d.channel}: {d.error}" for d in deliveries if d.error) or None
        if pending:
            note.status = NotificationStatus.QUEUED
            note.next_attempt_at = min(d.next_attempt_at for d in pending)
        elif sent:
            note.status, note.sent_at = NotificationStatus.SENT, now
        elif all(d.status == NotificationStatus.LOGGED for d in deliveries):
            note.status, note.sent_at = NotificationStatus.LOGGED, now
        else:
            note.status = NotificationStatus.FAILED
        log.info(
            "alert delivery",
            extra={"status": note.status, "channels": note.channels_sent, "recipients": len(deliveries)},
        )
        return note.status
