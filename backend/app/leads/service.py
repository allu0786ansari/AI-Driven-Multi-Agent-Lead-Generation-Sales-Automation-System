"""What a salesperson can do with a lead from the dashboard (spec Section 3.2).

Every action is recorded in lead_activity. Manual messages go through the
Send Gate exactly like the agents' messages (sender = salesperson), so the
same window, consent and opt-out rules apply.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.db.enums import Channel, Direction, LeadStatus, PricingCategory, Sender
from app.db.models import Lead, LeadActivity, Message, User
from app.domain.errors import Conflict
from app.domain.principal import Principal
from app.messaging.channels import CHANNELS, ReplyOption
from app.messaging.send_gate import OutboundContent, SendResult, queue_message, wrote_after_opt_out

CLOSED_STATUSES = (LeadStatus.CONVERTED, LeadStatus.LOST)


def _actor(session: Session, lead: Lead, actor: str | Principal) -> tuple[str, str | None]:
    """(label, user_id) of whoever acted: a Principal, a team member's email, or "system"."""
    if isinstance(actor, Principal):
        return actor.label, actor.user_id
    if actor == "system":
        return actor, None
    user_id = session.scalar(
        select(User.user_id).where(User.business_id == lead.business_id, User.email == actor)
    )
    return actor, user_id


def record(session: Session, lead: Lead, actor: str | Principal, kind: str, **detail: Any) -> None:
    """One line of the lead's activity. `actor`: the Principal (or an email, or "system")."""
    actor, actor_user_id = _actor(session, lead, actor)
    session.add(
        LeadActivity(
            business_id=lead.business_id,
            lead_id=lead.lead_id,
            actor=actor,
            actor_user_id=actor_user_id,
            kind=kind,
            detail=detail,
        )
    )


# ------------------------------------------------------------------ lead state


def set_status(session: Session, lead: Lead, status: LeadStatus, actor: str | Principal) -> None:
    if lead.status == status:
        return
    old = lead.status
    # Only if the status is still the one the caller saw (D-055): two people marking the same
    # sale at once must not record it - or credit it - twice.
    changed = session.execute(
        update(Lead)
        .where(Lead.lead_id == lead.lead_id, Lead.status == old)
        .values(status=status)
        .execution_options(synchronize_session=False)
    ).rowcount
    if changed != 1:
        raise Conflict("Someone else changed this lead's status just now. Reload to see it.")
    record(session, lead, actor, "status", old=old, new=status, owner=lead.assigned_user_id)
    lead.status = status
    if status in CLOSED_STATUSES:
        lead.nurture_next_at = None  # Week 5: no follow-ups for closed leads
        lead.closed_at = utcnow()
    else:
        lead.closed_at = None
    # Week 8 (D-046): a sale earns credit for the owner; undoing it within 30 days reverses it.
    from app.services.credits import CreditService

    credits = CreditService(session, lead.business_id)
    if status == LeadStatus.CONVERTED:
        credits.lead_won(lead)
    elif old == LeadStatus.CONVERTED:
        credits.sale_undone(lead)
    stage = {
        LeadStatus.CONVERTED: "bought",
        LeadStatus.LOST: "lost",
        LeadStatus.CONTACTED: "contacted",
        LeadStatus.HOT: "qualified",
    }.get(LeadStatus(status))
    if stage:
        from app.meta_feedback import queue_stage

        queue_stage(session, lead, stage)  # Week 6: lead stages back to Meta (when enabled)


def take_over(session: Session, lead: Lead, actor: str | Principal, reason: str = "manual") -> None:
    """A person handles the chat; the assistant stops. Ownership is unchanged (only admins assign)."""
    if lead.is_human_takeover:
        return
    lead.is_human_takeover = True
    record(session, lead, actor, "takeover", reason=reason)


def release(session: Session, lead: Lead, actor: str | Principal) -> None:
    """Hand the conversation back to the assistant. It answers the customer's next message."""
    if not lead.is_human_takeover:
        return
    lead.is_human_takeover = False
    record(session, lead, actor, "release")


# --------------------------------------------------------------- reply options


def reply_options(session: Session, lead: Lead, now: datetime | None = None) -> list[ReplyOption]:
    """What the salesperson may send now, on each channel we can reach the customer on.

    The same rules as the Send Gate, from the same channel objects. A customer who
    opted out can still be answered after they write again (D-030), but never sent
    a template.
    """
    now = now or utcnow()
    if lead.erased_at is not None:
        return []
    opted_out = ""
    if lead.opted_out and not wrote_after_opt_out(lead):
        opted_out = "This customer opted out. You can reply if they write to you again."
    return [
        channel.reply_option(session, lead, now, opted_out)
        for channel in CHANNELS.values()
        if channel.reachable(lead)
    ]


def default_channel(session: Session, lead: Lead) -> str | None:
    """The channel of the customer's latest message (not counting comments)."""
    channel = session.scalar(
        select(Message.channel)
        .where(
            Message.lead_id == lead.lead_id,
            Message.direction == Direction.INBOUND,
            Message.media_type != "comment",
        )
        .order_by(Message.timestamp.desc())
        .limit(1)
    )
    return channel or lead.preferred_channel


# -------------------------------------------------------------- manual message


def send_manual(
    session: Session,
    lead: Lead,
    actor: str | Principal,
    channel: str,
    client_message_id: str,
    text: str | None = None,
    template_name: str | None = None,
    template_params: list[str] | None = None,
    template_category: PricingCategory = PricingCategory.MARKETING,
) -> SendResult:
    """Queue a salesperson's message. Taking part in the chat takes it over from the assistant."""
    content = (
        OutboundContent(
            template_name=template_name,
            template_params=template_params or [],
            template_category=template_category,
        )
        if template_name
        else OutboundContent(text=(text or "").strip())
    )
    result = queue_message(
        session,
        lead,
        content,
        idempotency_key=f"manual:{client_message_id}",
        sender=Sender.SALESPERSON,
        channel=Channel(channel),
    )
    if result.message is not None and result.reason != "already queued (idempotent)":
        _, user_id = _actor(session, lead, actor)
        result.message.sent_by_user_id = user_id
        take_over(session, lead, actor, reason="replied manually")
        record(session, lead, actor, "message", channel=channel, template=template_name)
        if user_id is not None:  # Week 8: the owner's first reply may earn a fast-reply credit
            from app.services.credits import CreditService

            CreditService(session, lead.business_id).owner_replied(lead, user_id)
    return result


# ----------------------------------------------------------------- inbox data


def latest_messages(session: Session, lead_ids: list[str]) -> dict[str, Message]:
    if not lead_ids:
        return {}
    latest = (
        select(Message.lead_id, func.max(Message.timestamp).label("ts"))
        .where(Message.lead_id.in_(lead_ids))
        .group_by(Message.lead_id)
        .subquery()
    )
    rows = session.scalars(
        select(Message).join(
            latest, and_(Message.lead_id == latest.c.lead_id, Message.timestamp == latest.c.ts)
        )
    ).all()
    return {m.lead_id: m for m in rows}


def hot_feedback(activity: list[LeadActivity]) -> bool | None:
    """The salesperson's latest answer to "is this lead really hot?"."""
    for a in reversed(activity):
        if a.kind == "feedback":
            return bool(a.detail.get("agree"))
    return None


def needs_you_condition():  # noqa: ANN201
    """A person is handling it, or it is hot and nobody has contacted it yet."""
    return (Lead.is_human_takeover.is_(True) & Lead.status.not_in(CLOSED_STATUSES)) | (
        Lead.status == LeadStatus.HOT
    )
