"""Performance, credits and referral links (Week 8, D-046, D-047).

GET /api/performance/me                     your results, credits, rank and statement
GET /api/performance/me/referral            your WhatsApp link and code
GET /api/performance/me/referral/qr.svg     the link as a QR code (to print or share)
GET /api/performance/team                   every salesperson, the queue, totals (admins)
GET /api/performance/users/{user_id}        one salesperson's page (admins)
GET /api/credits/policy                     how credits are earned (everyone)
"""

from __future__ import annotations

import io
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel

from app.auth.deps import CurrentPrincipal, Db, allow
from app.config import get_settings
from app.domain.credits import POLICY, REVERSAL_WINDOW, RULE_BOOK
from app.domain.errors import NotFound, RuleViolation
from app.domain.referral import prefilled_message, whatsapp_link
from app.domain.roles import Permission
from app.repositories.users import UserRepository
from app.services.performance import PerformanceService, PersonStats

router = APIRouter(prefix="/api", tags=["performance"])

Days = Annotated[int, Query(ge=1, le=365)]


class ReplySpeedOut(BaseModel):
    replied: int
    waiting: int
    median_minutes: float | None
    within_5_min_pct: float | None
    within_60_min_pct: float | None


class PersonOut(BaseModel):
    user_id: str
    name: str
    email: str
    is_active: bool
    open_leads: int
    limit: int
    received: int
    received_from_admin: int
    received_from_own_link: int
    own_link_qualified: int
    won: int
    lost: int
    win_rate_pct: float | None
    reply: ReplySpeedOut
    credits: int
    credits_all_time: int
    rank: int | None


class StatementLine(BaseModel):
    entry_id: str
    created_at: datetime
    lead_id: str | None
    rule: str
    points: int
    reason: str
    reverses_entry_id: str | None
    policy_version: int


class PersonPage(BaseModel):
    days: int
    person: PersonOut
    ranked_among: int  # active salespeople
    statement: list[StatementLine]


class QueueOut(BaseModel):
    unassigned_open: int
    oldest_waiting_minutes: float | None
    assigned_in_period: int
    median_minutes_to_assign: float | None


class TeamPage(BaseModel):
    days: int
    people: list[PersonOut]
    queue: QueueOut
    totals: dict[str, int]


class RuleOut(BaseModel):
    rule: str
    points: str
    title: str
    explanation: str


class PolicyOut(BaseModel):
    version: int
    reversal_window_days: int
    rules: list[RuleOut]


class ReferralOut(BaseModel):
    code: str
    link: str | None  # None until WHATSAPP_DISPLAY_NUMBER is set
    message: str  # what the customer's first message says
    note: str


def _person(p: PersonStats) -> PersonOut:
    data = {k: v for k, v in vars(p).items() if k not in {"reply", "referral_code"}}
    return PersonOut(**data, reply=ReplySpeedOut(**vars(p.reply)))


def _page(svc: PerformanceService, user_id: str, days: int) -> PersonPage:
    stats, entries, ranked = svc.person(user_id, days)
    return PersonPage(
        days=days,
        person=_person(stats),
        ranked_among=ranked,
        statement=[StatementLine.model_validate(e, from_attributes=True) for e in entries],
    )


@router.get("/performance/me", response_model=PersonPage, dependencies=[allow(Permission.PERFORMANCE_OWN)])
def my_performance(me: CurrentPrincipal, db: Db, days: Days = 30) -> PersonPage:
    """Your results for the last `days` days, your credits and rank, and your credit statement."""
    return _page(PerformanceService(db, me), me.user_id, days)


@router.get(
    "/performance/users/{user_id}",
    response_model=PersonPage,
    dependencies=[allow(Permission.PERFORMANCE_TEAM)],
)
def person_performance(user_id: str, me: CurrentPrincipal, db: Db, days: Days = 30) -> PersonPage:
    return _page(PerformanceService(db, me), user_id, days)


@router.get("/performance/team", response_model=TeamPage, dependencies=[allow(Permission.PERFORMANCE_TEAM)])
def team_performance(me: CurrentPrincipal, db: Db, days: Days = 30) -> TeamPage:
    """Every salesperson ranked by credits, the unassigned queue, and totals."""
    t = PerformanceService(db, me).team(days)
    return TeamPage(
        days=t.days, people=[_person(p) for p in t.people], queue=QueueOut(**vars(t.queue)), totals=t.totals
    )


@router.get("/credits/policy", response_model=PolicyOut, dependencies=[allow(Permission.NOTIFICATIONS)])
def credit_policy() -> PolicyOut:
    """How credits are earned. The same for everyone; nobody can change points by hand."""
    return PolicyOut(
        version=POLICY.version,
        reversal_window_days=REVERSAL_WINDOW.days,
        rules=[
            RuleOut(rule=str(r.rule), points=r.points, title=r.title, explanation=r.explanation)
            for r in RULE_BOOK
        ],
    )


def _my_code(db: Db, me: CurrentPrincipal) -> str:
    user = UserRepository(db, me.business_id).get(me.user_id or "")
    if user is None or not user.referral_code:
        raise RuleViolation("Only salespeople have a referral link.")
    return user.referral_code


@router.get(
    "/performance/me/referral", response_model=ReferralOut, dependencies=[allow(Permission.PERFORMANCE_OWN)]
)
def my_referral(me: CurrentPrincipal, db: Db) -> ReferralOut:
    """Your own WhatsApp link: new customers who start the chat through it become your leads."""
    code = _my_code(db, me)
    number = get_settings().whatsapp_display_number
    return ReferralOut(
        code=code,
        link=whatsapp_link(number, code) if number else None,
        message=prefilled_message(code),
        note=(
            "Share the link or QR code. A new customer who starts the chat through it is yours "
            "and counts as your own lead. Customers already in the system are not moved."
            if number
            else "Ask your admin to set the business WhatsApp number (WHATSAPP_DISPLAY_NUMBER) to get a link."
        ),
    )


@router.get("/performance/me/referral/qr.svg", dependencies=[allow(Permission.PERFORMANCE_OWN)])
def my_referral_qr(me: CurrentPrincipal, db: Db) -> Response:
    import segno

    number = get_settings().whatsapp_display_number
    if not number:
        raise NotFound("No business WhatsApp number is set (WHATSAPP_DISPLAY_NUMBER).")
    out = io.BytesIO()
    segno.make(whatsapp_link(number, _my_code(db, me)), error="m").save(out, kind="svg", scale=8, border=2)
    return Response(out.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})
