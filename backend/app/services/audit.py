"""Writing and reading the audit log (D-042)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditEvent
from app.domain.audit import AuditAction
from app.domain.principal import Principal
from app.domain.roles import Permission
from app.repositories.audit import AuditRepository


class AuditService:
    def __init__(self, session: Session, principal: Principal, ip: str | None = None) -> None:
        self._principal = principal
        self._ip = ip
        self._repo = AuditRepository(session, principal.business_id)

    def record(
        self,
        action: AuditAction,
        *,
        target_type: str | None = None,
        target_id: str | None = None,
        **detail: Any,
    ) -> AuditEvent:
        """Add one entry as the current principal. Never raises for permissions: everyone is audited."""
        return self._repo.add(
            AuditEvent(
                actor_user_id=self._principal.user_id,
                actor=self._principal.label,
                action=str(action),
                target_type=target_type,
                target_id=target_id,
                detail={k: v for k, v in detail.items() if v is not None},
                ip=self._ip,
            )
        )

    def latest(
        self,
        *,
        action: str | None = None,
        actor_user_id: str | None = None,
        target_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        before: datetime | None = None,
        limit: int = 50,
    ) -> list[AuditEvent]:
        self._principal.require(Permission.AUDIT_VIEW)
        return self._repo.latest(
            action=action, actor_user_id=actor_user_id, target_id=target_id,
            since=since, until=until, before=before, limit=min(limit, 10_000),
        )  # fmt: skip
