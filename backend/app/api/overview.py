"""The admin's Overview page (Week 14, D-081): the whole business at a glance.

One request, so the page loads at once: what needs an admin now (the queue, hot leads,
people at their limit, failing parts), today's numbers, the team (who is signed in now),
and the system (health, errors, speed, backups). Each item links to the page that has
the details.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from app.auth.deps import CurrentPrincipal, Db, allow
from app.db.base import utcnow
from app.db.enums import LeadStatus, Role
from app.db.models import ErrorGroup, Lead, Message, User, UserSession
from app.domain.roles import Permission
from app.leads import service
from app.ops import perf
from app.ops.health import SystemHealth
from app.repositories.leads import CLOSED, open_lead_counts, unassigned_condition
from app.services.assignment import assignment_config
from app.services.notifications import NotificationService

router = APIRouter(prefix="/api", tags=["overview"])

ACTIVE_NOW = timedelta(minutes=15)


def _attention(**facts: Any) -> list[dict[str, str]]:  # noqa: ANN401
    """Plain sentences, most urgent first: [{level: bad|warn, text, link}]."""
    items: list[dict[str, str]] = []
    if facts["system"] == "down":
        items.append(
            {"level": "bad", "text": "The server is not working properly.", "link": "/settings/system"}
        )
    if facts["oldest_unassigned_minutes"] is not None and facts["oldest_unassigned_minutes"] >= 60:
        n = facts["unassigned"]
        hours = facts["oldest_unassigned_minutes"] // 60
        items.append(
            {
                "level": "bad" if hours >= 4 else "warn",
                "text": f"{n} lead{'s' if n != 1 else ''} waiting for an owner, the oldest for {hours} h.",
                "link": "/leads?view=unassigned",
            }
        )
    if facts["hot_unanswered"]:
        n = facts["hot_unanswered"]
        items.append(
            {
                "level": "warn",
                "text": f"{n} hot lead{'s' if n != 1 else ''} not answered by a person yet.",
                "link": "/leads",
            }  # fmt: skip
        )
    for name in facts["at_limit"]:
        items.append({"level": "warn", "text": f"{name} is at their open-lead limit.", "link": "/team"})
    if facts["new_errors"]:
        n = facts["new_errors"]
        items.append(
            {
                "level": "warn",
                "text": f"{n} new kind{'s' if n != 1 else ''} of error today.",
                "link": "/settings/errors",
            }  # fmt: skip
        )
    if facts["slow"]:
        items.append(
            {"level": "warn", "text": "Answers were slow in the last hour.", "link": "/settings/performance"}
        )
    for c in facts["bad_checks"]:
        items.append({"level": "bad", "text": c, "link": "/settings/system"})
    return items


@router.get("/overview", dependencies=[allow(Permission.ANALYTICS_VIEW)])
def overview(me: CurrentPrincipal, db: Db, request: Request) -> dict[str, Any]:
    now = utcnow()
    bid = me.business_id
    from app.analytics.queries import Period

    day = Period.last(1, now)
    today_start = day.start

    # -- leads
    unassigned_q = select(func.count(), func.min(Lead.created_at)).where(
        Lead.business_id == bid, unassigned_condition()
    )
    unassigned, oldest = db.execute(unassigned_q).one()
    needs_you = db.scalar(
        select(func.count())
        .select_from(Lead)
        .where(Lead.business_id == bid, Lead.erased_at.is_(None), service.needs_you_condition())
    )
    hot_unanswered = db.scalar(
        select(func.count())
        .select_from(Lead)
        .where(
            Lead.business_id == bid,
            Lead.status == LeadStatus.HOT,
            Lead.is_human_takeover.is_(False),
            Lead.erased_at.is_(None),
        )
    )
    new_today = db.scalar(
        select(func.count()).select_from(Lead).where(Lead.business_id == bid, Lead.created_at >= today_start)
    )
    bought_today = db.scalar(
        select(func.count())
        .select_from(Lead)
        .where(Lead.business_id == bid, Lead.status == LeadStatus.CONVERTED, Lead.closed_at >= today_start)
    )
    msgs = dict(
        db.execute(
            select(Message.direction, func.count())
            .where(Message.business_id == bid, Message.timestamp >= today_start)
            .group_by(Message.direction)
        ).all()
    )
    open_total = db.scalar(
        select(func.count())
        .select_from(Lead)
        .where(Lead.business_id == bid, Lead.status.not_in(CLOSED), Lead.erased_at.is_(None))
    )

    # -- team
    limit_default = assignment_config(db, bid).max_open_leads
    counts = open_lead_counts(db, bid)
    people = db.scalars(
        select(User).where(User.business_id == bid, User.is_active.is_(True), User.deleted_at.is_(None))
    ).all()
    seen = dict(
        db.execute(
            select(UserSession.user_id, func.max(UserSession.last_seen_at))
            .where(
                UserSession.business_id == bid, UserSession.ended_at.is_(None), UserSession.expires_at > now
            )
            .group_by(UserSession.user_id)
        ).all()
    )
    team = []
    for u in sorted(people, key=lambda u: (u.role != Role.ADMIN, (u.name or u.email).lower())):
        last: datetime | None = seen.get(u.user_id)
        limit = u.max_open_leads or limit_default
        team.append(
            {
                "user_id": u.user_id,
                "name": u.name or u.email,
                "role": u.role,
                "open_leads": counts.get(u.user_id, 0),
                "limit": limit if u.role == Role.SALESPERSON else None,
                "active_now": last is not None and now - last <= ACTIVE_NOW,
                "last_active_at": last,
            }
        )
    at_limit = [t["name"] for t in team if t["limit"] and t["open_leads"] >= t["limit"]]

    # -- system
    health = SystemHealth(db, getattr(request.app.state, "worker", None)).report(full=False)
    open_errors = db.scalar(select(func.count()).select_from(ErrorGroup).where(ErrorGroup.status == "open"))
    new_errors = db.scalar(
        select(func.count())
        .select_from(ErrorGroup)
        .where(ErrorGroup.status == "open", ErrorGroup.first_seen_at >= now - timedelta(days=1))
    )
    perf.flush(db)
    hour = perf.overall(db, "http", now - timedelta(hours=1))
    p95 = hour.percentile(95)
    from app.config import get_settings

    slow = bool(p95 and hour.count >= 10 and p95 > get_settings().perf_slow_ms)
    db.commit()

    oldest_minutes = int((now - oldest).total_seconds() // 60) if oldest else None
    return {
        "generated_at": now,
        "attention": _attention(
            system=health.status,
            unassigned=unassigned or 0,
            oldest_unassigned_minutes=oldest_minutes,
            hot_unanswered=hot_unanswered or 0,
            at_limit=at_limit,
            new_errors=new_errors or 0,
            slow=slow,
            bad_checks=[f"{c.label}: {c.detail}" for c in health.checks if c.status == "bad"],
        ),
        "leads": {
            "unassigned": unassigned or 0,
            "oldest_unassigned_minutes": oldest_minutes,
            "needs_you": needs_you or 0,
            "hot_unanswered": hot_unanswered or 0,
            "open": open_total or 0,
        },
        "today": {
            "new_leads": new_today or 0,
            "bought": bought_today or 0,
            "messages_in": msgs.get("inbound", 0),
            "messages_out": msgs.get("outbound", 0),
        },
        "team": team,
        "alerts_unread": NotificationService(db, me).unread_count(),
        "system": {
            "status": health.status,
            "checks": [
                {"key": c.key, "label": c.label, "status": c.status, "detail": c.detail}
                for c in health.checks
            ],
            "open_errors": open_errors or 0,
            "new_errors_24h": new_errors or 0,
            "requests_last_hour": hour.count,
            "p95_ms_last_hour": None if p95 is None else round(min(p95, hour.maximum)),
            "error_rate_last_hour": round(hour.error_rate, 4),
            "slow": slow,
        },
    }
