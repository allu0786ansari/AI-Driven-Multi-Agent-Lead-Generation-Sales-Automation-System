"""Giving leads to salespeople (Week 8, D-045).

Rules enforced here and nowhere else:
- only admins (LEADS_ASSIGN) assign, move or unassign leads; new leads from ads,
  forms, comments and DMs wait in the "Unassigned" queue until they do;
- a lead can only go to an active salesperson of the same business (admins don't own leads);
- an admin can't give a lead to someone at their open-lead limit;
- a customer who comes through a salesperson's own link is theirs automatically
  (never refused for capacity) and stays credited to them as the source forever;
- every change is written to lead_assignments (history), lead_activity (shown on the
  lead) and, for admin actions, the audit log; the new owner gets a dashboard alert;
- when a salesperson is deactivated, their open leads go back to the queue.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.alerts.notify import notify
from app.db.base import new_id, utcnow
from app.db.enums import NotificationKind, Role
from app.db.models import BusinessSetting, Lead, LeadAssignment, User
from app.domain.assignment import (
    Assignee,
    AssignmentConfig,
    AssignReason,
    CapacityRule,
    LeastLoaded,
    SuggestionStrategy,
)
from app.domain.audit import AuditAction
from app.domain.errors import Conflict, NotFound, RuleViolation
from app.domain.principal import Principal
from app.domain.roles import Permission
from app.leads.service import CLOSED_STATUSES, record
from app.repositories.leads import LeadRepository, open_lead_counts
from app.repositories.users import UserRepository
from app.services.audit import AuditService

SETTINGS_KEY = "assignment"


def assignment_config(session: Session, business_id: str) -> AssignmentConfig:
    row = session.get(BusinessSetting, (business_id, SETTINGS_KEY))
    return AssignmentConfig.model_validate(row.value) if row else AssignmentConfig()


def save_assignment_config(session: Session, principal: Principal, config: AssignmentConfig) -> None:
    principal.require(Permission.SETTINGS_MANAGE)
    row = session.get(BusinessSetting, (principal.business_id, SETTINGS_KEY))
    value = config.model_dump(mode="json")
    old = row.value if row else AssignmentConfig().model_dump(mode="json")
    if row is None:
        session.add(BusinessSetting(business_id=principal.business_id, key=SETTINGS_KEY, value=value))
    else:
        row.value = value
    AuditService(session, principal).record(
        AuditAction.SETTINGS_CHANGED, target_type="setting", target_id=SETTINGS_KEY, old=old, new=value
    )
    session.flush()


def _display(user: User | None) -> str | None:
    return (user.name or user.email) if user else None


class AssignmentService:
    def __init__(
        self,
        session: Session,
        principal: Principal,
        ip: str | None = None,
        suggestions: SuggestionStrategy | None = None,
    ) -> None:
        self._session = session
        self._principal = principal
        self._ip = ip
        self._users = UserRepository(session, principal.business_id)
        self._suggestions = suggestions or LeastLoaded()

    # ------------------------------------------------------------------ reads

    def assignees(self) -> list[Assignee]:
        """Active salespeople with their open leads and limit, for the admin's assign menu."""
        self._principal.require(Permission.LEADS_ASSIGN)
        return self._assignees()

    def suggestion(self) -> Assignee | None:
        return self._suggestions.suggest(self.assignees())

    def _assignees(self) -> list[Assignee]:
        config = assignment_config(self._session, self._principal.business_id)
        counts = open_lead_counts(self._session, self._principal.business_id)
        return [
            Assignee(
                u.user_id,
                u.name,
                u.email,
                counts.get(u.user_id, 0),
                u.max_open_leads or config.max_open_leads,
            )
            for u in self._users.active_salespeople()
        ]

    # ---------------------------------------------------------------- writes

    def assign(self, lead_id: str, to_user_id: str | None, note: str = "") -> Lead:
        """Give the lead to `to_user_id`, move it there, or (None) put it back in the queue."""
        self._principal.require(Permission.LEADS_ASSIGN)
        lead = LeadRepository(self._session, self._principal).get_or_raise(lead_id)
        if lead.erased_at is not None:
            raise RuleViolation("This lead's personal data was erased; it can't be assigned.")
        if to_user_id == lead.assigned_user_id:
            return lead
        if to_user_id is None:
            return self._change(lead, None, AssignReason.UNASSIGN, note)
        target = self._users.get(to_user_id)
        if target is None:
            raise NotFound("Team member not found")
        if target.role != Role.SALESPERSON or not target.is_active:
            raise RuleViolation("Leads can only be given to an active salesperson.")
        if lead.status not in CLOSED_STATUSES:  # a closed lead doesn't take up room
            assignee = next((a for a in self._assignees() if a.user_id == target.user_id), None)
            problem = CapacityRule.check(assignee) if assignee else None
            if problem:
                raise Conflict(problem)
        reason = AssignReason.MANUAL if lead.assigned_user_id is None else AssignReason.REASSIGN
        return self._change(lead, target, reason, note)

    def _change(self, lead: Lead, target: User | None, reason: AssignReason, note: str) -> Lead:
        previous = self._session.get(User, lead.assigned_user_id) if lead.assigned_user_id else None
        apply_assignment(self._session, lead, target, reason, self._principal, note)
        AuditService(self._session, self._principal, self._ip).record(
            AuditAction.LEAD_ASSIGNED,
            target_type="lead",
            target_id=lead.lead_id,
            reason=str(reason),
            to=_display(target),
            previous=_display(previous),
            note=note or None,
        )
        return lead


def apply_assignment(
    session: Session,
    lead: Lead,
    target: User | None,
    reason: AssignReason,
    actor: Principal,
    note: str = "",
) -> LeadAssignment:
    """The one place a lead's owner changes. Callers have already checked the rules."""
    previous_id = lead.assigned_user_id
    previous = session.get(User, previous_id) if previous_id else None
    now = utcnow()
    row = LeadAssignment(
        assignment_id=new_id(),
        business_id=lead.business_id,
        lead_id=lead.lead_id,
        from_user_id=previous_id,
        to_user_id=target.user_id if target else None,
        assigned_by_user_id=actor.user_id,
        reason=reason,
        note=note.strip()[:500],
        created_at=now,
    )
    session.add(row)
    lead.assigned_user_id = target.user_id if target else None
    lead.assigned_at = now if target else None
    record(
        session, lead, actor, "assign",
        old=_display(previous), new=_display(target), reason=str(reason), note=note.strip()[:500] or None,
    )  # fmt: skip
    if target is not None and reason != AssignReason.REFERRAL:
        message = f"{actor.name or actor.email} gave you this lead."
        if note.strip():
            message += f" Note: {note.strip()}"
        notify(
            session, lead, NotificationKind.LEAD_ASSIGNED, message, f"assigned:{row.assignment_id}",
            dashboard_only=True,
        )  # fmt: skip
    session.flush()
    return row


def assign_from_referral(session: Session, lead: Lead, salesperson: User) -> None:
    """A new customer came through `salesperson`'s link: theirs, and credited to them as the source."""
    lead.sourced_by_user_id = salesperson.user_id
    apply_assignment(
        session, lead, salesperson, AssignReason.REFERRAL, Principal.system(lead.business_id),
        f"Customer came through {salesperson.name or salesperson.email}'s link",
    )  # fmt: skip


def release_open_leads(
    session: Session, user: User, actor: Principal, reason: AssignReason = AssignReason.OWNER_DEACTIVATED
) -> int:
    """`user` was deactivated (or made an admin): their open leads go back to the admin's queue."""
    leads = session.scalars(
        select(Lead).where(
            Lead.business_id == user.business_id,
            Lead.assigned_user_id == user.user_id,
            Lead.status.not_in(CLOSED_STATUSES),
        )
    ).all()
    for lead in leads:
        apply_assignment(session, lead, None, reason, actor)
    return len(leads)
