"""The audit log. Append-only: this class has no update or delete."""

from __future__ import annotations

from datetime import datetime

from app.db.models import AuditEvent
from app.repositories.base import BusinessScopedRepository


class AuditRepository(BusinessScopedRepository[AuditEvent]):
    model = AuditEvent
    label = "Audit record"

    def latest(
        self,
        *,
        action: str | None = None,
        actor_user_id: str | None = None,
        before: datetime | None = None,
        limit: int = 50,
    ) -> list[AuditEvent]:
        where = []
        if action:
            # "team" matches every team.* action; "team.user_created" only that one.
            where.append(
                AuditEvent.action.startswith(action) if "." not in action else AuditEvent.action == action
            )
        if actor_user_id:
            where.append(AuditEvent.actor_user_id == actor_user_id)
        if before is not None:
            where.append(AuditEvent.created_at < before)
        return self.find(*where, order_by=[AuditEvent.created_at.desc()], limit=limit)
