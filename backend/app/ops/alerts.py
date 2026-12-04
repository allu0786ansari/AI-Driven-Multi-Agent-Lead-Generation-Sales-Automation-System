"""Alerts about the installation itself, to the admins (Week 11, D-059).

"The off-site backup failed", "12 errors in the last 15 minutes", "the audit log
was changed". They go through the same outbox as lead alerts (dashboard, email,
Telegram), to every active admin, and cannot be switched off per person.

Each topic is sent at most once per `every` (default a day), so a problem that
lasts does not flood anyone; the System page always shows the current state.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.db.enums import NotificationKind, NotificationStatus
from app.db.models import Business, Notification
from app.ops import status

log = logging.getLogger(__name__)


def system_alert(
    session: Session,
    topic: str,
    title: str,
    body: str,
    *,
    every: timedelta = timedelta(days=1),
    business_id: str | None = None,
) -> list[Notification]:
    """Queue `title` / `body` for the admins of every active business (or one). Throttled per topic."""
    key = f"alert:{topic}" + (f":{business_id}" if business_id else "")
    last = status.when(status.read(session, key))
    now = utcnow()
    if last is not None and now - last < every:
        return []
    businesses = (
        [business_id]
        if business_id
        else list(session.scalars(select(Business.business_id).where(Business.is_active.is_(True))))
    )
    stamp = now.strftime("%Y%m%d%H%M")
    notes = []
    for bid in businesses:
        note = Notification(
            business_id=bid,
            lead_id=None,
            kind=NotificationKind.SYSTEM,
            title=f"⚙️ {title}",
            body=body,
            idempotency_key=f"system:{topic}:{bid}:{stamp}",
            status=NotificationStatus.QUEUED,
        )
        session.add(note)
        notes.append(note)
    status.write(session, key, title=title)
    log.warning("system alert", extra={"topic": topic, "title": title})
    return notes
