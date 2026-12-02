"""The audit log for admins (Week 7 API; the page with filters comes in Week 10)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.auth.deps import CurrentPrincipal, Db, allow
from app.domain.roles import Permission
from app.services.audit import AuditService

router = APIRouter(prefix="/api/audit", tags=["audit"], dependencies=[allow(Permission.AUDIT_VIEW)])


class AuditOut(BaseModel):
    audit_id: str
    created_at: datetime
    actor: str
    actor_user_id: str | None
    action: str
    target_type: str | None
    target_id: str | None
    detail: dict[str, Any]
    ip: str | None


@router.get("", response_model=list[AuditOut])
def list_audit(
    me: CurrentPrincipal,
    db: Db,
    action: Annotated[str | None, Query(description='e.g. "team" or "auth.login_failed"')] = None,
    actor_user_id: str | None = None,
    before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AuditOut]:
    """Newest first. Page back with `before` = the created_at of the last row you have."""
    rows = AuditService(db, me).latest(action=action, actor_user_id=actor_user_id, before=before, limit=limit)
    return [AuditOut.model_validate(r, from_attributes=True) for r in rows]
