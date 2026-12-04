"""How long customer data is kept (Week 11, D-061; spec Section 11, DPDP "storage limitation").

Settings -> Customer data:
  - erase_inactive_after_months: a customer with no activity (no message either way,
    no status change) for this many months has their personal data erased, exactly
    as "Erase personal data" on the lead page does. Empty = never (the default
    until the business decides; the proposal lists it as an open question).
  - keep_buyers: customers marked Bought are kept (warranty, repeat orders).
  - webhook_events_days: the raw copies of what Meta sent (Activity page) are
    deleted after this many days once handled. They contain names, numbers and
    message text, and are only needed for checking the setup.

The worker applies it once a day. Each erased customer is one audit entry by
"system" with the reason; the anonymous row stays for the analytics.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.db.enums import EventStatus, LeadStatus
from app.db.models import Business, InboundEvent, Lead
from app.db.session import session_scope
from app.domain.audit import AuditAction
from app.domain.principal import Principal
from app.leads.erase import erase_personal_data
from app.services.audit import AuditService
from app.services.settings_store import SettingsSection

log = logging.getLogger(__name__)

BATCH = 200  # customers erased per run; the rest follow the next day
HANDLED = (EventStatus.PROCESSED, EventStatus.IGNORED, EventStatus.FAILED)


class RetentionPolicy(BaseModel):
    erase_inactive_after_months: int | None = Field(default=None, ge=3, le=120)
    keep_buyers: bool = True
    webhook_events_days: int = Field(default=90, ge=7, le=3650)


SECTION: SettingsSection[RetentionPolicy] = SettingsSection(
    "retention", RetentionPolicy, title="Customer data"
)


def _months_ago(now: datetime, months: int) -> datetime:
    return now - timedelta(days=round(months * 30.44))


def _due_leads(business_id: str, policy: RetentionPolicy, now: datetime) -> Any:
    if policy.erase_inactive_after_months is None:
        return None
    cutoff = _months_ago(now, policy.erase_inactive_after_months)
    last = func.coalesce(Lead.last_activity_at, Lead.created_at)
    q = select(Lead).where(Lead.business_id == business_id, Lead.erased_at.is_(None), last < cutoff)
    if policy.keep_buyers:
        q = q.where(or_(Lead.status.is_(None), Lead.status != LeadStatus.CONVERTED))
    return q


def preview(
    session: Session, business_id: str, policy: RetentionPolicy | None = None, now: datetime | None = None
) -> dict[str, Any]:
    """What the next run would do with `policy` (default: the saved one)."""
    now = now or utcnow()
    policy = policy or SECTION.load(session, business_id)
    q = _due_leads(business_id, policy, now)
    leads = session.scalar(select(func.count()).select_from(q.subquery())) if q is not None else 0
    events = session.scalar(
        select(func.count())
        .select_from(InboundEvent)
        .where(
            or_(InboundEvent.business_id == business_id, InboundEvent.business_id.is_(None)),
            InboundEvent.status.in_(HANDLED),
            InboundEvent.received_at < now - timedelta(days=policy.webhook_events_days),
        )
    )
    return {"customers_to_erase": leads or 0, "webhook_events_to_delete": events or 0}


def run(now: datetime | None = None) -> dict[str, int]:
    """The worker's daily pass over every business. Each customer is erased in its own transaction."""
    now = now or utcnow()
    totals = {"customers_erased": 0, "webhook_events_deleted": 0}
    with session_scope() as s:
        businesses = list(s.scalars(select(Business.business_id)))
    for bid in businesses:
        with session_scope() as s:
            policy = SECTION.load(s, bid)
            totals["webhook_events_deleted"] += (
                s.execute(
                    delete(InboundEvent).where(
                        or_(InboundEvent.business_id == bid, InboundEvent.business_id.is_(None)),
                        InboundEvent.status.in_(HANDLED),
                        InboundEvent.received_at < now - timedelta(days=policy.webhook_events_days),
                    )
                ).rowcount
                or 0
            )
            q = _due_leads(bid, policy, now)
            ids = list(s.scalars(q.with_only_columns(Lead.lead_id).limit(BATCH))) if q is not None else []
        for lead_id in ids:
            with session_scope() as s:
                lead = s.get(Lead, lead_id)
                if lead is None or lead.erased_at is not None:
                    continue
                inactive_since = (lead.last_activity_at or lead.created_at).date().isoformat()
                system = Principal.system(bid)
                erase_personal_data(s, lead, system)
                AuditService(s, system).record(
                    AuditAction.LEAD_ERASED,
                    target_type="lead",
                    target_id=lead_id,
                    reason="retention",
                    inactive_since=inactive_since,
                    months=policy.erase_inactive_after_months,
                )
            totals["customers_erased"] += 1
    if any(totals.values()):
        log.info("retention pass", extra=totals)
    return totals
