"""Send Gate (proposal Section 3, spec Section 9): the only way to send a message.

Every outbound message is decided here, in this order:

  1. Idempotency    - the same key never creates a second message
  2. Opt-out        - nothing the business starts goes to a lead who opted out
                      (templates, follow-ups). If the customer writes again
                      afterwards, normal replies to that conversation are
                      allowed (Week 5, D-030). The opt-out confirmation itself
                      is always allowed.
  3. Human takeover - the assistant and follow-ups stay silent while a
                      salesperson has the conversation
  4. Guardrails     - agent text must pass the price/claim checks
  5. The channel    - WhatsApp, Instagram or Messenger decides the rest
                      (app/messaging/channels.py, Week 9):
                      WhatsApp: free-form text only inside the 24h service
                      window, otherwise a pre-approved template; marketing
                      templates need recorded opt-in; free inside the 72h free
                      entry window (opened by replying within 24h to a
                      Click-to-WhatsApp message), otherwise priced from the
                      rate card in Settings.
                      Instagram/Messenger: DMs only within 24h of the lead's
                      last message on that channel; one private reply per
                      comment within 7 days of the comment; no templates.

Allowed messages are written to the outbox as `queued`, in the caller's
transaction; app/messaging/outbox.py sends them after that transaction commits.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.guardrails import validate_reply
from app.db.base import utcnow
from app.db.enums import Channel, DeliveryStatus, Direction, Sender
from app.db.models import Lead, Message
from app.messaging.channels import (
    CTWA_REPLY_DEADLINE,
    FREE_ENTRY_WINDOW,
    Plan,
    channel_for,
    last_inbound_at,
)
from app.messaging.content import Decision, OutboundContent
from app.rag.records import ProductRecord

__all__ = [
    "CTWA_REPLY_DEADLINE",
    "FREE_ENTRY_WINDOW",
    "Decision",
    "OutboundContent",
    "SendResult",
    "last_inbound_at",
    "queue_message",
    "wrote_after_opt_out",
]

log = logging.getLogger(__name__)


@dataclass
class SendResult:
    decision: Decision
    reason: str = ""
    message: Message | None = None


def wrote_after_opt_out(lead: Lead) -> bool:
    """The customer messaged us after opting out, so replying to them is allowed."""
    return (
        lead.opted_out_at is not None
        and lead.last_inbound_at is not None
        and lead.last_inbound_at > lead.opted_out_at
    )


def queue_message(
    session: Session,
    lead: Lead,
    content: OutboundContent,
    *,
    idempotency_key: str,
    sender: Sender = Sender.AGENT,
    channel: Channel = Channel.WHATSAPP,
    context_products: list[ProductRecord] | None = None,
    customer_text: str = "",
    allow_opted_out: bool = False,
    now: datetime | None = None,
) -> SendResult:
    now = now or utcnow()

    existing = session.scalar(select(Message).where(Message.idempotency_key == idempotency_key))
    if existing is not None:
        return SendResult(Decision.QUEUED, "already queued (idempotent)", existing)

    def blocked(reason: str) -> SendResult:
        log.info("send blocked", extra={"reason": reason, "lead_id": lead.lead_id})
        return SendResult(Decision.BLOCKED, reason)

    if lead.opted_out and not allow_opted_out:
        if content.is_template or sender == Sender.NURTURE or not wrote_after_opt_out(lead):
            return blocked("lead opted out")
    if sender in (Sender.AGENT, Sender.NURTURE) and lead.is_human_takeover:
        return blocked("human takeover active")
    if (content.text is None) == (content.template_name is None):
        raise ValueError("OutboundContent needs exactly one of text or template_name")
    if sender == Sender.AGENT and context_products is not None and content.text is not None:
        check = validate_reply(content.text, context_products, customer_text)
        if not check.ok:
            return blocked("guardrail: " + "; ".join(check.problems))

    impl = channel_for(channel)
    if impl is None:
        return blocked(f"channel {channel} not supported")
    plan = impl.plan(session, lead, content, now)
    if not isinstance(plan, Plan):
        if plan.decision == Decision.BLOCKED:
            return blocked(plan.reason)
        return SendResult(plan.decision, plan.reason)
    return _record(session, lead, channel, sender, content, plan, idempotency_key, now)


def _record(
    session: Session,
    lead: Lead,
    channel: Channel,
    sender: Sender,
    content: OutboundContent,
    plan: Plan,
    idempotency_key: str,
    now: datetime,
) -> SendResult:
    message = Message(
        business_id=lead.business_id,
        lead_id=lead.lead_id,
        channel=channel,
        direction=Direction.OUTBOUND,
        sender=sender,
        text=plan.preview,
        template_name=content.template_name,
        pricing_category=plan.category,
        estimated_cost=plan.cost,
        delivery_status=DeliveryStatus.QUEUED,
        idempotency_key=idempotency_key,
        payload=plan.payload,
        timestamp=now,
        next_attempt_at=now,
    )
    session.add(message)
    lead.messaging_cost_estimate = Decimal(str(lead.messaging_cost_estimate or 0)) + plan.cost
    lead.last_activity_at = now
    session.flush()
    return SendResult(Decision.QUEUED, "", message)
