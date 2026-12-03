"""Applying the credit policy to what happened (Week 8, D-046).

Called from the places where the events happen (the assistant's scoring, a
salesperson's message, a status change) inside the same database transaction,
so an entry exists exactly when its event does. Nobody calls this service to
"give points": there is no such method.
"""

from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.base import utcnow
from app.db.enums import Role
from app.db.models import CreditEntry, Lead, User
from app.domain.assignment import AssignmentConfig, AssignReason, working_clock_start
from app.domain.credits import (
    POLICY,
    WIN_RULES,
    Award,
    CreditEvent,
    CreditPolicy,
    LeadQualified,
    LeadWon,
    OwnerFirstReply,
    Rule,
)
from app.repositories.credits import CreditRepository
from app.repositories.leads import latest_assignment_to

log = logging.getLogger(__name__)


def lead_label(lead: Lead) -> str:
    """How a lead appears on a credit statement: the name, or the last digits of the number."""
    if lead.erased_at is not None:
        return "an erased lead"
    if lead.name and not lead.name.startswith("+"):
        return lead.name.split()[0][:40]
    phone = lead.contact_phone or ""
    return f"…{phone[-4:]}" if phone else "a lead"


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=ZoneInfo("UTC"))


class CreditService:
    def __init__(self, session: Session, business_id: str, policy: CreditPolicy = POLICY) -> None:
        self._session = session
        self._repo = CreditRepository(session, business_id)
        self._policy = policy

    # --------------------------------------------------------------- events in

    def lead_qualified(self, lead: Lead) -> list[CreditEntry]:
        """The assistant's scoring rated a lead warm or hot (never a manual status change)."""
        return self._apply(LeadQualified(lead.lead_id, lead_label(lead), lead.sourced_by_user_id))

    def owner_replied(self, lead: Lead, user_id: str, at: datetime | None = None) -> list[CreditEntry]:
        """`user_id` sent a personal message on `lead`. Counts only if they own it."""
        if lead.assigned_user_id != user_id:
            return []
        latest = latest_assignment_to(self._session, lead.lead_id, user_id)
        if latest is None or latest.reason == AssignReason.MIGRATED:
            # Owned since before Week 8: when they got it, and whether they already replied, is unknown.
            return []
        given = latest.created_at
        from app.services.assignment import assignment_config  # (imports this module)

        config: AssignmentConfig = assignment_config(self._session, lead.business_id)
        start = working_clock_start(_aware(given), config, ZoneInfo(get_settings().business_timezone))
        return self._apply(
            OwnerFirstReply(lead.lead_id, lead_label(lead), user_id, start, _aware(at or utcnow()))
        )

    def lead_won(self, lead: Lead) -> list[CreditEntry]:
        owner = lead.assigned_user_id
        if owner is not None:
            role = self._session.scalar(select(User.role).where(User.user_id == owner))
            if role != Role.SALESPERSON:
                owner = None  # only salespeople earn credits
        cycle = self._session.scalar(
            select(func.count()).where(CreditEntry.lead_id == lead.lead_id, CreditEntry.rule == Rule.WON)
        )
        return self._apply(
            LeadWon(lead.lead_id, lead_label(lead), owner, lead.sourced_by_user_id, int(cycle or 0))
        )

    def sale_undone(self, lead: Lead, now: datetime | None = None) -> list[CreditEntry]:
        """The lead left Bought. Within the reversal window its sale points are taken back."""
        now = now or utcnow()
        entries = self._repo.for_lead(lead.lead_id)
        reversed_ids = {e.reverses_entry_id for e in entries if e.reverses_entry_id}
        out = []
        for e in entries:
            if e.rule not in WIN_RULES or e.entry_id in reversed_ids or e.points == 0:
                continue
            if not self._policy.reversible(e.rule, _aware(e.created_at), _aware(now)):
                continue  # a sale that stood for 30 days stays
            out.append(
                self._repo.add(
                    CreditEntry(
                        user_id=e.user_id,
                        lead_id=e.lead_id,
                        rule=Rule.REVERSAL,
                        points=-e.points,
                        policy_version=self._policy.version,
                        reason=f"Sale undone: {lead_label(lead)}",
                        reverses_entry_id=e.entry_id,
                        idempotency_key=f"reversal:{e.entry_id}",
                    )
                )
            )
        return out

    # ------------------------------------------------------------- internals

    def _apply(self, event: CreditEvent) -> list[CreditEntry]:
        made = []
        for award in self._policy.evaluate(event):
            if self._repo.exists(award.key):
                continue  # each award once, however often the event repeats
            made.append(self._write(event, award))
        if made:
            log.info("credits", extra={"lead_id": event.lead_id, "rules": [str(m.rule) for m in made]})
        return made

    def _write(self, event: CreditEvent, award: Award) -> CreditEntry:
        return self._repo.add(
            CreditEntry(
                user_id=award.user_id,
                lead_id=event.lead_id,
                rule=award.rule,
                points=award.points,
                policy_version=self._policy.version,
                reason=award.reason[:255],
                idempotency_key=award.key,
            )
        )
