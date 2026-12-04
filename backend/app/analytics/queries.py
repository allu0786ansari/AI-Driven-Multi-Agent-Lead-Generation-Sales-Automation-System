"""The Analytics page's numbers as query classes (Week 10, D-056; definitions: D-033).

Each section of the page is one class with one job. They share a `Period` (the last
N days in the business's time zone) and a `LeadsInPeriod` (the period's leads and
their messages, loaded once and reused by every section). `SummaryReport` and
`CostReport` put sections together into the API's answers.

Definitions:
- Period: the last N days, by the business's time zone; leads count in the
  period they arrived in.
- First response: from the customer's first message (or, for a lead form, the
  moment the lead arrived) to the first message we sent after it - assistant,
  automatic or salesperson.
- Replied: the customer wrote at least once after our first message.
- Qualified / hot: score at or above the warm / hot threshold (Settings).
- Bought: status "converted".
- Re-engaged by a follow-up: the customer wrote within 7 days after one.
- Costs: estimated WhatsApp cost of messages sent in the period (Meta bills
  per delivered message; check the real invoice).

Computed in Python over the period's rows: fast enough for one shop's volumes
(thousands of leads a month). At larger scale each class can move to SQL
aggregates without changing its output.
"""

from __future__ import annotations

import math
import statistics
from abc import ABC, abstractmethod
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import cached_property
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.base import utcnow
from app.db.enums import ConsentType, Direction, LeadSource, LeadStatus, NotificationKind, Sender
from app.db.models import ConsentEvent, Lead, LeadActivity, Message, Notification
from app.qualify.config import QualificationConfig
from app.qualify.config import get_config as get_qualification
from app.services.business_settings import RATES

RE_ENGAGE_WINDOW = timedelta(days=7)
RESPONSE_TARGET_SECONDS = 60
HOT_LABEL_TARGET_PCT = 80


def aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=ZoneInfo("UTC"))


def pct(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


@dataclass(frozen=True)
class Period:
    days: int
    start: datetime
    end: datetime
    tz: ZoneInfo
    day_list: tuple[date, ...]

    @classmethod
    def last(cls, days: int, now: datetime | None = None, tz_name: str | None = None) -> Period:
        tz = ZoneInfo(tz_name or get_settings().business_timezone)
        now = now or utcnow()
        today = now.astimezone(tz).date()
        first_day = today - timedelta(days=days - 1)
        start = datetime.combine(first_day, datetime.min.time(), tz)
        return cls(days, start, now, tz, tuple(first_day + timedelta(days=i) for i in range(days)))

    @property
    def today(self) -> date:
        return self.end.astimezone(self.tz).date()

    def day_of(self, dt: datetime) -> date:
        return aware(dt).astimezone(self.tz).date()

    def as_dict(self) -> dict[str, Any]:
        return {"days": self.days, "from": self.start, "to": self.end, "timezone": str(self.tz)}


@dataclass
class LeadsInPeriod:
    """The period's leads and their messages, loaded once for every section."""

    session: Session
    business_id: str
    period: Period
    rules: QualificationConfig
    _messages: dict[str, list[Message]] | None = field(default=None, repr=False)

    @cached_property
    def leads(self) -> list[Lead]:
        return list(
            self.session.scalars(
                select(Lead).where(Lead.business_id == self.business_id, Lead.created_at >= self.period.start)
            ).all()
        )

    def messages(self, lead: Lead) -> list[Message]:
        if self._messages is None:
            self._messages = defaultdict(list)
            ids = [lead.lead_id for lead in self.leads]
            for i in range(0, len(ids), 500):
                rows = self.session.scalars(
                    select(Message).where(Message.lead_id.in_(ids[i : i + 500])).order_by(Message.timestamp)
                ).all()
                for m in rows:
                    self._messages[m.lead_id].append(m)
        return self._messages.get(lead.lead_id, [])

    def score(self, lead: Lead) -> int:
        return lead.qualification_score or 0

    def qualified(self, lead: Lead) -> bool:
        return self.score(lead) >= self.rules.warm_threshold

    def hot(self, lead: Lead) -> bool:
        return self.score(lead) >= self.rules.hot_threshold


class Section(ABC):
    """One part of the report."""

    key: str

    def __init__(self, data: LeadsInPeriod) -> None:
        self.data = data
        self.session = data.session
        self.business_id = data.business_id
        self.period = data.period

    @abstractmethod
    def run(self) -> Any: ...  # noqa: ANN401


class LeadVolume(Section):
    key = "leads"

    def run(self) -> dict[str, Any]:
        leads, p = self.data.leads, self.period
        per_day = Counter(p.day_of(lead.created_at) for lead in leads)
        return {
            "total": len(leads),
            "today": per_day.get(p.today, 0),
            "last_7_days": sum(per_day.get(p.today - timedelta(days=i), 0) for i in range(7)),
            "by_source": dict(Counter(lead.source or "unknown" for lead in leads).most_common()),
            "by_channel": dict(Counter(lead.preferred_channel or "unknown" for lead in leads).most_common()),
            "by_status": dict(Counter(lead.status for lead in leads).most_common()),
        }


class DailyLeads(Section):
    key = "daily"

    def run(self) -> list[dict[str, Any]]:
        p = self.period
        per_day = Counter(p.day_of(lead.created_at) for lead in self.data.leads)
        hot = Counter(p.day_of(lead.created_at) for lead in self.data.leads if self.data.hot(lead))
        return [{"date": d.isoformat(), "leads": per_day.get(d, 0), "hot": hot.get(d, 0)} for d in p.day_list]


def replied(messages: list[Message]) -> bool:
    first_out = next((m for m in messages if m.direction == Direction.OUTBOUND), None)
    if first_out is None:
        return False
    return any(
        m.direction == Direction.INBOUND and aware(m.timestamp) > aware(first_out.timestamp) for m in messages
    )


class Funnel(Section):
    """Captured -> replied -> qualified -> hot -> bought, and the rates between them."""

    key = "funnel"

    @cached_property
    def _counts(self) -> dict[str, int]:
        d = self.data
        leads = d.leads
        return {
            "captured": len(leads),
            "replied": sum(1 for lead in leads if replied(d.messages(lead))),
            "qualified": sum(1 for lead in leads if d.qualified(lead)),
            "hot": sum(1 for lead in leads if d.hot(lead) or lead.status == LeadStatus.HOT),
            "bought": sum(1 for lead in leads if lead.status == LeadStatus.CONVERTED),
            "lost": sum(1 for lead in leads if lead.status == LeadStatus.LOST),
        }

    def counts(self) -> dict[str, int]:
        return self._counts

    def run(self) -> list[dict[str, Any]]:
        c = self.counts()
        return [{"stage": s, "count": c[s]} for s in ("captured", "replied", "qualified", "hot", "bought")]

    def rates(self) -> dict[str, float | None]:
        c = self.counts()
        return {
            "reply_rate_pct": pct(c["replied"], c["captured"]),
            "qualified_pct": pct(c["qualified"], c["captured"]),
            "conversion_pct": pct(c["bought"], c["captured"]),
            "win_rate_pct": pct(c["bought"], c["bought"] + c["lost"]),  # of leads marked Bought or Lost
        }


class FirstResponse(Section):
    key = "first_response"

    @staticmethod
    def seconds(lead: Lead, messages: list[Message]) -> float | None:
        inbound = [m for m in messages if m.direction == Direction.INBOUND]
        if lead.source == LeadSource.AD_FORM:
            start = aware(lead.created_at)  # submitting the form is their first action
        elif inbound:
            start = aware(inbound[0].timestamp)
        else:
            return None
        for m in messages:
            if m.direction == Direction.OUTBOUND and aware(m.timestamp) >= start:
                return max(0.0, (aware(m.timestamp) - start).total_seconds())
        return None

    def run(self) -> dict[str, Any]:
        times: list[float] = []
        unanswered = 0
        for lead in self.data.leads:
            msgs = self.data.messages(lead)
            secs = self.seconds(lead, msgs)
            if secs is None:
                if lead.source == LeadSource.AD_FORM or any(m.direction == Direction.INBOUND for m in msgs):
                    unanswered += 1
            else:
                times.append(secs)
        times.sort()
        return {
            "measured": len(times),
            "unanswered": unanswered,
            "median_seconds": round(statistics.median(times), 1) if times else None,
            "p95_seconds": round(times[math.ceil(0.95 * len(times)) - 1], 1) if times else None,
            "within_target_pct": pct(sum(1 for t in times if t <= RESPONSE_TARGET_SECONDS), len(times)),
            "target_seconds": RESPONSE_TARGET_SECONDS,
        }


class Handoffs(Section):
    key = "handoffs"

    def run(self) -> int:
        return len(
            self.session.scalars(
                select(Notification.notification_id).where(
                    Notification.business_id == self.business_id,
                    Notification.kind == NotificationKind.HANDOFF,
                    Notification.created_at >= self.period.start,
                )
            ).all()
        )


class FollowUps(Section):
    key = "follow_ups"

    @staticmethod
    def re_engaged(messages: list[Message]) -> bool:
        sent = [aware(m.timestamp) for m in messages if m.sender == Sender.NURTURE]
        inbound = [aware(m.timestamp) for m in messages if m.direction == Direction.INBOUND]
        return any(any(f < t <= f + RE_ENGAGE_WINDOW for t in inbound) for f in sent)

    def run(self) -> dict[str, Any]:
        d = self.data
        followed_up = [lead for lead in d.leads if any(m.sender == Sender.NURTURE for m in d.messages(lead))]
        sent = self.session.scalars(
            select(Message.message_id).where(
                Message.business_id == self.business_id,
                Message.sender == Sender.NURTURE,
                Message.timestamp >= self.period.start,
            )
        ).all()
        consent = self.session.execute(
            select(ConsentEvent.type, ConsentEvent.source).where(
                ConsentEvent.business_id == self.business_id, ConsentEvent.timestamp >= self.period.start
            )
        ).all()
        return {
            "sent": len(sent),
            "leads_followed_up": len(followed_up),
            "re_engaged": sum(1 for lead in followed_up if self.re_engaged(d.messages(lead))),
            "opt_ins": sum(1 for t, _ in consent if t == ConsentType.OPT_IN),
            "opt_ins_by_source": dict(
                Counter(src or "unknown" for t, src in consent if t == ConsentType.OPT_IN)
            ),
            "opt_outs": sum(1 for t, _ in consent if t == ConsentType.OPT_OUT),
        }


class HotLabelFeedback(Section):
    """How often salespeople agreed that a "hot" lead was hot (the last answer per lead counts)."""

    key = "hot_label_feedback"

    def run(self) -> dict[str, Any]:
        rows = self.session.scalars(
            select(LeadActivity)
            .where(
                LeadActivity.business_id == self.business_id,
                LeadActivity.kind == "feedback",
                LeadActivity.created_at >= self.period.start,
            )
            .order_by(LeadActivity.created_at)
        ).all()
        latest = {a.lead_id: bool(a.detail.get("agree")) for a in rows}
        agreed = sum(latest.values())
        return {
            "answered": len(latest),
            "agreed": agreed,
            "agreement_pct": pct(agreed, len(latest)),
            "target_pct": HOT_LABEL_TARGET_PCT,
        }


class MessagingCosts(Section):
    key = "costs"

    def run(self) -> dict[str, Any]:
        p = self.period
        rows = self.session.scalars(
            select(Message).where(
                Message.business_id == self.business_id,
                Message.direction == Direction.OUTBOUND,
                Message.timestamp >= p.start,
            )
        ).all()
        sent = [m for m in rows if m.delivery_status != "failed"]
        total = sum((Decimal(str(m.estimated_cost or 0)) for m in sent), Decimal("0"))
        by_day: dict[date, Decimal] = defaultdict(Decimal)
        by_channel: dict[str, Decimal] = defaultdict(Decimal)
        by_category: dict[str, dict[str, Any]] = {}
        for m in sent:
            cost = Decimal(str(m.estimated_cost or 0))
            by_day[p.day_of(m.timestamp)] += cost
            by_channel[m.channel] += cost
            cat = by_category.setdefault(m.pricing_category or "none", {"messages": 0, "cost": Decimal("0")})
            cat["messages"] += 1
            cat["cost"] += cost

        funnel = Funnel(self.data).counts()
        service_rate = RATES.load(self.session, self.business_id).service
        free_entry = by_category.get("free_entry", {}).get("messages", 0)

        def per(n: int) -> Decimal | None:
            return (total / n).quantize(Decimal("0.01")) if n else None

        return {
            "period": p.as_dict(),
            "currency": "INR",
            "total": total.quantize(Decimal("0.01")),
            "messages": len(sent),
            "daily": [
                {"date": d.isoformat(), "cost": by_day.get(d, Decimal("0")).quantize(Decimal("0.01"))}
                for d in p.day_list
            ],
            "by_channel": {k: v.quantize(Decimal("0.01")) for k, v in by_channel.items()},
            "by_category": {
                k: {"messages": v["messages"], "cost": v["cost"].quantize(Decimal("0.01"))}
                for k, v in by_category.items()
            },
            "per_lead": per(funnel["captured"]),
            "per_qualified_lead": per(funnel["qualified"]),
            "per_bought_lead": per(funnel["bought"]),
            "saved_by_free_entry_window": (service_rate * free_entry).quantize(Decimal("0.01")),
            "note": "Estimates from the message prices in Settings; Meta's invoice is the real figure.",
        }


class BaselineComparison(Section):
    """Before the lead desk (Settings -> Before automation) next to the same figures now (Week 12, D-068).

    `better` is from the business's side: a shorter first response, higher rates, lower cost.
    Leads per month are scaled from the period. Figures without a "before" are left out.
    """

    key = "baseline"

    def run(self) -> dict[str, Any] | None:
        from app.analytics.baseline import SECTION as BASELINE

        if not BASELINE.is_saved(self.session, self.business_id):
            return None
        before = BASELINE.load(self.session, self.business_id)
        funnel = Funnel(self.data)
        rates = funnel.rates()
        first = FirstResponse(self.data).run()
        costs = MessagingCosts(self.data).run()
        per_month = round(funnel.counts()["captured"] * 30 / self.period.days) if self.period.days else None
        now_minutes = round(first["median_seconds"] / 60, 1) if first["median_seconds"] is not None else None
        per_qualified = (
            float(costs["per_qualified_lead"]) if costs["per_qualified_lead"] is not None else None
        )
        rows = [
            (
                "first_response_minutes",
                "Median first response (minutes)",
                before.first_response_minutes,
                now_minutes,
                "lower",
            ),
            (
                "reply_rate_pct",
                "Leads who reply (%)",
                before.reply_rate_pct,
                rates["reply_rate_pct"],
                "higher",
            ),
            ("conversion_pct", "Leads who buy (%)", before.conversion_pct, rates["conversion_pct"], "higher"),
            (
                "cost_per_qualified_lead_inr",
                "Messaging cost per qualified lead (₹)",
                before.cost_per_qualified_lead_inr,
                per_qualified,
                "lower",
            ),
            ("leads_per_month", "Leads per month", before.leads_per_month, per_month, "higher"),
        ]
        out = []
        for key, label, was, now, good in rows:
            if was is None:
                continue
            better = None if now is None or now == was else (now < was) == (good == "lower")
            out.append({"key": key, "label": label, "before": was, "now": now, "better": better})
        return {
            "measured_from": before.measured_from,
            "measured_to": before.measured_to,
            "notes": before.notes,
            "rows": out,
        }


class Report:
    """Loads the period's data once and runs the sections over it."""

    def __init__(
        self, session: Session, business_id: str, days: int = 30, now: datetime | None = None
    ) -> None:
        self.data = LeadsInPeriod(
            session, business_id, Period.last(days, now), get_qualification(session, business_id)
        )


class SummaryReport(Report):
    def run(self) -> dict[str, Any]:
        d = self.data
        funnel = Funnel(d)
        return {
            "period": d.period.as_dict(),
            LeadVolume.key: LeadVolume(d).run(),
            DailyLeads.key: DailyLeads(d).run(),
            Funnel.key: funnel.run(),
            "rates": funnel.rates(),
            FirstResponse.key: FirstResponse(d).run(),
            Handoffs.key: Handoffs(d).run(),
            FollowUps.key: FollowUps(d).run(),
            HotLabelFeedback.key: HotLabelFeedback(d).run(),
            BaselineComparison.key: BaselineComparison(d).run(),  # Week 12
        }


class CostReport(Report):
    def run(self) -> dict[str, Any]:
        return MessagingCosts(self.data).run()
