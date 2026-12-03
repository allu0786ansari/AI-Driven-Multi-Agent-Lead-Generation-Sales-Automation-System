"""Salesperson performance: one person's results, and the team table for admins (Week 8, D-047).

Definitions (shown in the dashboard next to each number):
- Period: the last N days in the business time zone.
- Leads received: leads given to the person in the period, split by how they arrived.
  "From your link" means the customer started the chat through their own link; "given by an
  admin" means it was assigned to them.
- Own-link leads qualified: own-link leads that earned the "qualified" credit (the scoring rated
  them warm or hot).
- First reply: from when the lead was given to the person (moved to the start of working hours)
  to their first personal message on it. Leads still waiting for their first reply are counted
  separately; they are not left out of the picture.
- Won / lost: leads they own that were marked Bought / Lost in the period. Win rate = won /
  (won + lost).
- Credits: the ledger total in the period (after reversals). Rank is among active salespeople, by
  credits in the same period; equal credits share a rank.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.base import utcnow
from app.db.enums import Direction, LeadStatus, Role, Sender
from app.db.models import CreditEntry, Lead, LeadAssignment, Message, User
from app.domain.assignment import AssignReason, working_clock_start
from app.domain.credits import Rule
from app.domain.errors import NotFound, PermissionDenied, RuleViolation
from app.domain.principal import Principal
from app.domain.roles import Permission
from app.repositories.credits import CreditRepository
from app.repositories.leads import CLOSED, open_lead_counts
from app.repositories.users import UserRepository
from app.services.assignment import assignment_config


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=ZoneInfo("UTC"))


def period_start(days: int, now: datetime) -> datetime:
    tz = ZoneInfo(get_settings().business_timezone)
    first_day = now.astimezone(tz).date() - timedelta(days=days - 1)
    return datetime.combine(first_day, datetime.min.time(), tz)


def _pct(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


@dataclass
class ReplySpeed:
    replied: int = 0
    waiting: int = 0  # given to them, still open, no personal message yet
    median_minutes: float | None = None
    within_5_min_pct: float | None = None
    within_60_min_pct: float | None = None


@dataclass
class PersonStats:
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
    reply: ReplySpeed
    credits: int
    credits_all_time: int
    rank: int | None = None  # among active salespeople, by credits in the period
    referral_code: str | None = None


@dataclass
class QueueStats:
    unassigned_open: int
    oldest_waiting_minutes: float | None
    assigned_in_period: int
    median_minutes_to_assign: float | None


@dataclass
class TeamStats:
    days: int
    people: list[PersonStats]
    queue: QueueStats
    totals: dict[str, int] = field(default_factory=dict)


class PerformanceService:
    def __init__(self, session: Session, principal: Principal, now: datetime | None = None) -> None:
        self._session = session
        self._principal = principal
        self._business_id = principal.business_id
        self._now = _aware(now or utcnow())
        self._credits = CreditRepository(session, principal.business_id)

    # ------------------------------------------------------------------ reads

    def person(self, user_id: str, days: int = 30) -> tuple[PersonStats, list[CreditEntry], int]:
        """One salesperson's results, their credit statement for the period, and how many rank."""
        if user_id == self._principal.user_id:
            self._principal.require(Permission.PERFORMANCE_OWN)
        elif not self._principal.can(Permission.PERFORMANCE_TEAM):
            raise PermissionDenied("You can only see your own performance.")
        user = UserRepository(self._session, self._business_id).get(user_id)
        if user is None:
            raise NotFound("Team member not found")
        if user.role != Role.SALESPERSON:
            raise RuleViolation("Performance and credits are kept for salespeople only.")
        start = period_start(days, self._now)
        team = self._team_rows(start)
        stats = next((p for p in team if p.user_id == user_id), None) or self._stats(user, start, {}, {}, {})
        return stats, self._credits.statement(user_id, start), sum(p.is_active for p in team)

    def team(self, days: int = 30) -> TeamStats:
        self._principal.require(Permission.PERFORMANCE_TEAM)
        start = period_start(days, self._now)
        people = self._team_rows(start)
        return TeamStats(
            days=days,
            people=people,
            queue=self._queue(start),
            totals={
                "received": sum(p.received for p in people),
                "won": sum(p.won for p in people),
                "lost": sum(p.lost for p in people),
                "credits": sum(p.credits for p in people),
                "open_leads": sum(p.open_leads for p in people),
            },
        )

    # ------------------------------------------------------------- internals

    def _team_rows(self, start: datetime) -> list[PersonStats]:
        period = self._credits.totals(start)
        ever = self._credits.totals()
        open_counts = open_lead_counts(self._session, self._business_id)
        users = self._session.scalars(
            select(User).where(User.business_id == self._business_id, User.role == Role.SALESPERSON)
        ).all()
        rows = [
            self._stats(u, start, period, ever, open_counts)
            for u in users
            if u.is_active or period.get(u.user_id) or open_counts.get(u.user_id)
        ]
        rows.sort(key=lambda p: (-p.credits, -p.won, p.name or p.email))
        rank, last = 0, None
        for i, p in enumerate(r for r in rows if r.is_active):
            if p.credits != last:
                rank, last = i + 1, p.credits
            p.rank = rank
        return rows

    def _stats(
        self,
        user: User,
        start: datetime,
        period: dict[str, int],
        ever: dict[str, int],
        open_counts: dict[str, int],
    ) -> PersonStats:
        uid = user.user_id
        config = assignment_config(self._session, self._business_id)
        given = self._session.execute(
            select(LeadAssignment.lead_id, LeadAssignment.reason, func.min(LeadAssignment.created_at))
            .where(
                LeadAssignment.business_id == self._business_id,
                LeadAssignment.to_user_id == uid,
                LeadAssignment.created_at >= start,
                # Owners carried over from before Week 8 were not "received" now, and their reply
                # times are unknown (D-048).
                LeadAssignment.reason != AssignReason.MIGRATED,
            )
            .group_by(LeadAssignment.lead_id, LeadAssignment.reason)
        ).all()
        first_given: dict[str, tuple[str, datetime]] = {}
        for lead_id, reason, at in given:
            if lead_id not in first_given or _aware(at) < first_given[lead_id][1]:
                first_given[lead_id] = (reason, _aware(at))
        own_link = {lid for lid, (r, _) in first_given.items() if r == AssignReason.REFERRAL}
        qualified = set(
            self._session.scalars(
                select(CreditEntry.lead_id).where(
                    CreditEntry.business_id == self._business_id,
                    CreditEntry.user_id == uid,
                    CreditEntry.rule == Rule.SOURCED_QUALIFIED,
                )
            )
        )
        closed = dict(
            self._session.execute(
                select(Lead.status, func.count())
                .where(
                    Lead.business_id == self._business_id,
                    Lead.assigned_user_id == uid,
                    Lead.status.in_(CLOSED),
                    Lead.closed_at >= start,
                )
                .group_by(Lead.status)
            ).all()
        )
        won, lost = closed.get(LeadStatus.CONVERTED, 0), closed.get(LeadStatus.LOST, 0)
        return PersonStats(
            user_id=uid,
            name=user.name,
            email=user.email,
            is_active=user.is_active,
            open_leads=open_counts.get(uid, 0),
            limit=user.max_open_leads or config.max_open_leads,
            received=len(first_given),
            received_from_admin=len(first_given) - len(own_link),
            received_from_own_link=len(own_link),
            own_link_qualified=len(own_link & qualified),
            won=won,
            lost=lost,
            win_rate_pct=_pct(won, won + lost),
            reply=self._reply_speed(uid, first_given, config),
            credits=period.get(uid, 0),
            credits_all_time=ever.get(uid, 0),
            referral_code=user.referral_code,
        )

    def _reply_speed(self, uid: str, first_given: dict[str, tuple[str, datetime]], config) -> ReplySpeed:  # noqa: ANN001
        if not first_given:
            return ReplySpeed()
        tz = ZoneInfo(get_settings().business_timezone)
        firsts = dict(
            self._session.execute(
                select(Message.lead_id, func.min(Message.timestamp))
                .where(
                    Message.lead_id.in_(list(first_given)),
                    Message.direction == Direction.OUTBOUND,
                    Message.sender == Sender.SALESPERSON,
                    Message.sent_by_user_id == uid,
                )
                .group_by(Message.lead_id)
            ).all()
        )
        still_theirs = set(
            self._session.scalars(
                select(Lead.lead_id).where(
                    Lead.lead_id.in_(list(first_given)),
                    Lead.assigned_user_id == uid,
                    Lead.status.not_in(CLOSED),
                )
            )
        )
        minutes, waiting = [], 0
        for lead_id, (_, given_at) in first_given.items():
            replied_at = firsts.get(lead_id)
            if replied_at is None:
                waiting += lead_id in still_theirs
                continue
            clock = working_clock_start(given_at, config, tz)
            minutes.append(max(0.0, (_aware(replied_at) - clock).total_seconds() / 60))
        if not minutes:
            return ReplySpeed(waiting=waiting)
        return ReplySpeed(
            replied=len(minutes),
            waiting=waiting,
            median_minutes=round(statistics.median(minutes), 1),
            within_5_min_pct=_pct(sum(m <= 5 for m in minutes), len(minutes)),
            within_60_min_pct=_pct(sum(m <= 60 for m in minutes), len(minutes)),
        )

    def _queue(self, start: datetime) -> QueueStats:
        waiting = self._session.scalars(
            select(Lead.created_at).where(
                Lead.business_id == self._business_id,
                Lead.assigned_user_id.is_(None),
                Lead.status.not_in(CLOSED),
                Lead.erased_at.is_(None),
            )
        ).all()
        oldest = min((_aware(c) for c in waiting), default=None)
        firsts = self._session.execute(
            select(LeadAssignment.lead_id, func.min(LeadAssignment.created_at))
            .where(
                LeadAssignment.business_id == self._business_id,
                LeadAssignment.reason == AssignReason.MANUAL,
                LeadAssignment.created_at >= start,
            )
            .group_by(LeadAssignment.lead_id)
        ).all()
        created = dict(
            self._session.execute(
                select(Lead.lead_id, Lead.created_at).where(Lead.lead_id.in_([lid for lid, _ in firsts]))
            ).all()
        )
        waits = [
            max(0.0, (_aware(at) - _aware(created[lid])).total_seconds() / 60)
            for lid, at in firsts
            if lid in created
        ]
        return QueueStats(
            unassigned_open=len(waiting),
            oldest_waiting_minutes=round((self._now - oldest).total_seconds() / 60, 1) if oldest else None,
            assigned_in_period=len(firsts),
            median_minutes_to_assign=round(statistics.median(waits), 1) if waits else None,
        )
