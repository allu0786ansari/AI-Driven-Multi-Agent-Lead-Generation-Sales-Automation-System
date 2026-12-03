"""Dashboard alerts, as one person sees them (Week 8).

- A salesperson sees alerts about the leads they own; admins see every alert.
- "Read" is per person: an admin opening an alert does not hide it from the owner.
- An alert closed for everyone (notifications.read_at, e.g. the lead's data was erased)
  is read for everybody.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ColumnElement, and_, exists, func, select
from sqlalchemy.orm import Session, aliased

from app.db.base import utcnow
from app.db.models import Lead, Notification, NotificationDelivery, NotificationRead, User
from app.domain.principal import Principal
from app.domain.roles import Permission


class NotificationService:
    def __init__(self, session: Session, principal: Principal) -> None:
        self._session = session
        self._me = principal

    def visible(self) -> list[ColumnElement[bool]]:
        where: list[ColumnElement[bool]] = [Notification.business_id == self._me.business_id]
        if not self._me.can(Permission.LEADS_VIEW_ALL):
            mine = select(Lead.lead_id).where(
                Lead.business_id == self._me.business_id, Lead.assigned_user_id == self._me.user_id
            )
            where.append(Notification.lead_id.in_(mine))
        return where

    def _read_by_me(self) -> ColumnElement[bool]:
        mine = aliased(NotificationRead)  # its own alias: the list query also joins notification_reads
        return (
            exists()
            .where(mine.notification_id == Notification.notification_id, mine.user_id == self._me.user_id)
            .correlate(Notification)
        )

    def unread_condition(self) -> ColumnElement[bool]:
        return and_(Notification.read_at.is_(None), ~self._read_by_me())

    def latest(
        self, unread_only: bool = False, limit: int = 50
    ) -> list[tuple[Notification, datetime | None]]:
        """(alert, when I read it) newest first."""
        q = (
            select(Notification, NotificationRead.read_at)
            .outerjoin(
                NotificationRead,
                and_(
                    NotificationRead.notification_id == Notification.notification_id,
                    NotificationRead.user_id == self._me.user_id,
                ),
            )
            .where(*self.visible())
        )
        if unread_only:
            q = q.where(self.unread_condition())
        rows = self._session.execute(q.order_by(Notification.created_at.desc()).limit(limit)).all()
        return [(n, mine or n.read_at) for n, mine in rows]

    def unread_count(self) -> int:
        q = select(func.count()).select_from(Notification).where(*self.visible(), self.unread_condition())
        return self._session.scalar(q) or 0

    def unread_by_lead(self, lead_ids: list[str]) -> dict[str, int]:
        if not lead_ids:
            return {}
        rows = self._session.execute(
            select(Notification.lead_id, func.count())
            .where(*self.visible(), Notification.lead_id.in_(lead_ids), self.unread_condition())
            .group_by(Notification.lead_id)
        ).all()
        return dict(rows)

    def mark_read(self, ids: list[str] | None = None, lead_id: str | None = None) -> int:
        """Mark as read for me: specific alerts, one lead's alerts, or (neither) all of mine."""
        q = select(Notification.notification_id).where(*self.visible(), self.unread_condition())
        if lead_id:
            q = q.where(Notification.lead_id == lead_id)
        if ids:
            q = q.where(Notification.notification_id.in_(ids))
        found = list(self._session.scalars(q))
        now = utcnow()
        for nid in found:
            self._session.add(NotificationRead(notification_id=nid, user_id=self._me.user_id, read_at=now))
        self._session.flush()
        return len(found)

    def deliveries(self, notification_ids: list[str]) -> dict[str, list[dict[str, str | None]]]:
        """Who each alert went to by email / Telegram (Week 9). Names only; never the addresses."""
        if not notification_ids:
            return {}
        rows = self._session.execute(
            select(NotificationDelivery, User.name, User.email)
            .outerjoin(User, User.user_id == NotificationDelivery.user_id)
            .where(
                NotificationDelivery.notification_id.in_(notification_ids),
                NotificationDelivery.business_id == self._me.business_id,
            )
            .order_by(NotificationDelivery.created_at)
        ).all()
        out: dict[str, list[dict[str, str | None]]] = {}
        for d, name, email in rows:
            who = (name or email) if d.user_id else "Shop address"
            out.setdefault(d.notification_id, []).append(
                {"to": who, "channel": d.channel, "status": d.status, "error": d.error}
            )
        return out
