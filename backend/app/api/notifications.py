"""Alerts for the salesperson, as shown in the dashboard."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import CurrentPrincipal, allow
from app.db.session import get_db
from app.domain.roles import Permission
from app.services.notifications import NotificationService

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class DeliveryOut(BaseModel):
    to: str  # the person's name, or "Shop address"
    channel: str
    status: str
    error: str | None = None


class NotificationOut(BaseModel):
    notification_id: str
    lead_id: str | None
    kind: str
    title: str
    body: str
    status: str
    channels_sent: list[str]
    error: str | None
    created_at: datetime
    sent_at: datetime | None
    read_at: datetime | None
    sent_to: list[DeliveryOut] = []  # Week 9: who got it by email / Telegram (names, not addresses)


@router.get("", response_model=list[NotificationOut], dependencies=[allow(Permission.NOTIFICATIONS)])
def list_notifications(
    me: CurrentPrincipal,
    db: Annotated[Session, Depends(get_db)],
    unread: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[NotificationOut]:
    """Your alerts (hot leads, handoffs, replies, leads given to you), newest first.

    A salesperson sees alerts about the leads they own; read/unread is per person.
    """
    service = NotificationService(db, me)
    rows = service.latest(unread_only=unread, limit=limit)
    sent_to = service.deliveries([n.notification_id for n, _ in rows])
    return [
        NotificationOut.model_validate(n, from_attributes=True).model_copy(
            update={
                "read_at": read_at,
                "sent_to": [DeliveryOut(**d) for d in sent_to.get(n.notification_id, [])],
            }
        )
        for n, read_at in rows
    ]


@router.get("/unread-count", dependencies=[allow(Permission.NOTIFICATIONS)])
def unread_count(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> dict[str, int]:
    return {"unread": NotificationService(db, me).unread_count()}


class MarkRead(BaseModel):
    ids: list[str] | None = Field(default=None, max_length=500)
    lead_id: str | None = None
    all: bool = False


@router.post("/read", dependencies=[allow(Permission.NOTIFICATIONS)])
def mark_read(
    body: MarkRead, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> dict[str, int]:
    """Mark alerts as read: specific ids, all alerts for one lead, or everything (all=true)."""
    if not (body.ids or body.lead_id or body.all):
        return {"marked": 0}
    marked = NotificationService(db, me).mark_read(ids=body.ids, lead_id=body.lead_id)
    db.commit()
    return {"marked": marked}
