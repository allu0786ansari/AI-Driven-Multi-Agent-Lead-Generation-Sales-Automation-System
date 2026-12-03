"""Leads, as one person may see them (Week 8, D-045)."""

from __future__ import annotations

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.db.enums import LeadStatus
from app.db.models import Lead, LeadAssignment
from app.domain.principal import Principal
from app.domain.roles import Permission
from app.repositories.base import BusinessScopedRepository

CLOSED = (LeadStatus.CONVERTED, LeadStatus.LOST)


class LeadRepository(BusinessScopedRepository[Lead]):
    """Every query is limited to the business, and - for a salesperson - to the leads they own.

    Built from the Principal, so a route cannot forget the second filter: a lead
    someone may not see looks exactly like a lead that does not exist.
    """

    model = Lead
    label = "Lead"

    def __init__(self, session: Session, principal: Principal) -> None:
        super().__init__(session, principal.business_id)
        self._owner_only = None if principal.can(Permission.LEADS_VIEW_ALL) else principal.user_id

    @property
    def sees_everything(self) -> bool:
        return self._owner_only is None

    def _select(self) -> Select[tuple[Lead]]:
        q = super()._select()
        if self._owner_only is not None:
            q = q.where(Lead.assigned_user_id == self._owner_only)
        return q

    def get(self, pk: str) -> Lead | None:
        lead = super().get(pk)
        if lead is not None and self._owner_only is not None and lead.assigned_user_id != self._owner_only:
            return None
        return lead

    def query(self) -> Select[tuple[Lead]]:
        """The visible leads, to add filters and ordering to."""
        return self._select()

    def count_where(self, *where) -> int:  # noqa: ANN002
        q = self._select().where(*where).with_only_columns(func.count()).order_by(None)
        return self.session.scalar(q) or 0


def unassigned_condition():  # noqa: ANN201
    """In the admin's queue: nobody owns it, it is not Bought/Lost, and its data was not erased."""
    return Lead.assigned_user_id.is_(None) & Lead.status.not_in(CLOSED) & Lead.erased_at.is_(None)


def open_lead_counts(session: Session, business_id: str) -> dict[str, int]:
    """Open (not Bought/Lost, not erased) leads per owner."""
    rows = session.execute(
        select(Lead.assigned_user_id, func.count())
        .where(
            Lead.business_id == business_id,
            Lead.assigned_user_id.is_not(None),
            Lead.status.not_in(CLOSED),
            Lead.erased_at.is_(None),
        )
        .group_by(Lead.assigned_user_id)
    ).all()
    return {uid: n for uid, n in rows}


def latest_assignment_to(session: Session, lead_id: str, user_id: str) -> LeadAssignment | None:
    return session.scalar(
        select(LeadAssignment)
        .where(LeadAssignment.lead_id == lead_id, LeadAssignment.to_user_id == user_id)
        .order_by(LeadAssignment.created_at.desc())
        .limit(1)
    )
