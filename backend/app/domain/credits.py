"""Performance credits: the rules (policy version 1, D-046). Pure logic, no database.

How credits work (also shown to every salesperson on their Performance page):

- Own lead qualified: +10 to the salesperson whose link brought the customer, when the
  assistant's scoring first rates the lead warm or hot.
- Fast first reply: +3 (within 5 min) or +1 (within 60 min) to the owner, for their first
  personal message after the lead was given to them, timed from the start of working hours.
- Sale: +20 to the owner when the lead is marked Bought.
- Own-lead sale bonus: +4 (20%) more if the lead came through the owner's own link.
- Originator assist: if one salesperson's link brought the lead and another sold it, the sale
  is split 15 (owner) + 5 (originator).
- Reversal: minus the original, if a sale is undone (status changed away from Bought) within
  30 days.

Principles, from common sales-crediting practice:
- **Only recorded events earn credit.** Nobody, an admin included, can type in, edit or delete points. A
  correction is a reversal entry made by a rule, and the original stays visible.
- **The source is locked at the first touch.** A lead belongs to the referral link it came through,
  and that never changes, even if an admin reassigns the lead.
- **Outcomes over activity.** No points for message counts; the sale carries most of the weight.
- **Self-sourcing is rewarded** (a 20% kicker), but only once the lead qualifies, so links shared
  with friends who never become customers earn nothing.
- **Splits are fixed in advance** (75/25 closer/originator), never decided case by case.
- **Speed matters.** The odds of qualifying a lead fall sharply after the first minutes. Night and
  holiday assignments start their clock at the next working hour.
- **Symmetric clawback.** A sale undone within 30 days is reversed; after that it stands.

Changing the rules means a new POLICY_VERSION. Entries keep the version they were made under, and
existing entries are never recalculated.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

POLICY_VERSION = 1
REVERSAL_WINDOW = timedelta(days=30)


class Rule(StrEnum):
    SOURCED_QUALIFIED = "sourced.qualified"
    REPLY_WITHIN_5_MIN = "reply.within_5_min"
    REPLY_WITHIN_60_MIN = "reply.within_60_min"
    WON = "won"
    WON_OWN_LEAD_BONUS = "won.own_lead_bonus"
    WON_ORIGINATOR_ASSIST = "won.originator_assist"
    REVERSAL = "reversal"


# The sale's rules: reversed together when a sale is undone.
WIN_RULES = frozenset({Rule.WON, Rule.WON_OWN_LEAD_BONUS, Rule.WON_ORIGINATOR_ASSIST})

POINTS = {
    Rule.SOURCED_QUALIFIED: 10,
    Rule.REPLY_WITHIN_5_MIN: 3,
    Rule.REPLY_WITHIN_60_MIN: 1,
    Rule.WON: 20,
    Rule.WON_OWN_LEAD_BONUS: 4,  # 20% of a sale
}
SPLIT_CLOSER = 15  # sale of another salesperson's lead: closer / originator, 75 / 25
SPLIT_ORIGINATOR = 5


@dataclass(frozen=True)
class RuleInfo:
    rule: Rule
    points: str
    title: str
    explanation: str


RULE_BOOK: tuple[RuleInfo, ...] = (
    RuleInfo(Rule.SOURCED_QUALIFIED, "+10", "Your lead qualified",
             "A customer who started the chat through your own WhatsApp link is rated warm or hot."),
    RuleInfo(Rule.REPLY_WITHIN_5_MIN, "+3", "Fast reply (5 minutes)",
             "Your first message to a lead given to you, within 5 minutes (working hours)."),
    RuleInfo(Rule.REPLY_WITHIN_60_MIN, "+1", "Reply within the hour",
             "Your first message to a lead given to you, within 60 minutes (working hours)."),
    RuleInfo(Rule.WON, "+20", "Sale",
             "A lead you own is marked Bought. If it came through another salesperson's link: +15."),
    RuleInfo(Rule.WON_OWN_LEAD_BONUS, "+4", "Own-lead sale bonus",
             "Extra 20% when the sale came through your own link."),
    RuleInfo(Rule.WON_ORIGINATOR_ASSIST, "+5", "Your lead sold by a colleague",
             "A lead from your link was reassigned and sold by someone else."),
    RuleInfo(Rule.REVERSAL, "−", "Reversal",
             "A sale undone within 30 days takes its points back. Nothing else ever removes points."),
)  # fmt: skip


# ------------------------------------------------------------------------- events


@dataclass(frozen=True)
class CreditEvent:
    lead_id: str
    lead_label: str  # shown on statements, e.g. "Asha (+91 98...)" - no message content


@dataclass(frozen=True)
class LeadQualified(CreditEvent):
    sourced_by_user_id: str | None


@dataclass(frozen=True)
class OwnerFirstReply(CreditEvent):
    owner_user_id: str
    clock_start: datetime  # given to the owner, moved to the start of working hours if needed
    replied_at: datetime


@dataclass(frozen=True)
class LeadWon(CreditEvent):
    owner_user_id: str | None
    sourced_by_user_id: str | None
    cycle: int  # 0 for the first sale of this lead, 1 if it was sold, undone and sold again, ...


@dataclass(frozen=True)
class Award:
    user_id: str
    rule: Rule
    points: int
    reason: str
    key: str  # one award per key, ever


# -------------------------------------------------------------------------- rules


class CreditRule(ABC):
    """One rule of the policy: turns an event it understands into awards."""

    handles: type[CreditEvent]

    @abstractmethod
    def awards(self, event: CreditEvent) -> list[Award]: ...


class OwnLeadQualifiedRule(CreditRule):
    handles = LeadQualified

    def awards(self, event: CreditEvent) -> list[Award]:
        assert isinstance(event, LeadQualified)
        if not event.sourced_by_user_id:
            return []
        return [
            Award(
                event.sourced_by_user_id,
                Rule.SOURCED_QUALIFIED,
                POINTS[Rule.SOURCED_QUALIFIED],
                f"Your lead {event.lead_label} qualified",
                f"sourced:{event.lead_id}",
            )
        ]


class FastFirstReplyRule(CreditRule):
    handles = OwnerFirstReply

    def awards(self, event: CreditEvent) -> list[Award]:
        assert isinstance(event, OwnerFirstReply)
        waited = max(timedelta(0), event.replied_at - event.clock_start)
        if waited <= timedelta(minutes=5):
            rule = Rule.REPLY_WITHIN_5_MIN
        elif waited <= timedelta(minutes=60):
            rule = Rule.REPLY_WITHIN_60_MIN
        else:
            return []
        minutes = max(1, round(waited.total_seconds() / 60))
        return [
            Award(
                event.owner_user_id,
                rule,
                POINTS[rule],
                f"Replied to {event.lead_label} in {minutes} min",
                # Once per lead and person: reassigning back and forth earns nothing more.
                f"reply:{event.lead_id}:{event.owner_user_id}",
            )
        ]


class SaleRule(CreditRule):
    handles = LeadWon

    def awards(self, event: CreditEvent) -> list[Award]:
        assert isinstance(event, LeadWon)
        owner, origin = event.owner_user_id, event.sourced_by_user_id
        if owner is None:
            return []  # sold while unassigned: nobody earned it
        key = f"won:{event.lead_id}:{event.cycle}"
        sale = f"Sale: {event.lead_label}"
        if origin is None:
            return [Award(owner, Rule.WON, POINTS[Rule.WON], sale, f"{key}:won")]
        if origin == owner:
            return [
                Award(owner, Rule.WON, POINTS[Rule.WON], sale, f"{key}:won"),
                Award(owner, Rule.WON_OWN_LEAD_BONUS, POINTS[Rule.WON_OWN_LEAD_BONUS],
                      f"Own-lead bonus: {event.lead_label}", f"{key}:bonus"),
            ]  # fmt: skip
        return [
            Award(owner, Rule.WON, SPLIT_CLOSER, f"{sale} (lead from a colleague's link)", f"{key}:won"),
            Award(origin, Rule.WON_ORIGINATOR_ASSIST, SPLIT_ORIGINATOR,
                  f"Your lead {event.lead_label} was sold by a colleague", f"{key}:assist"),
        ]  # fmt: skip


class CreditPolicy:
    """The set of rules in force. `evaluate` sends each event to the rules that handle it."""

    def __init__(self, rules: list[CreditRule], version: int = POLICY_VERSION) -> None:
        self.rules = rules
        self.version = version

    def evaluate(self, event: CreditEvent) -> list[Award]:
        return [a for r in self.rules if isinstance(event, r.handles) for a in r.awards(event)]

    @staticmethod
    def reversible(rule: str, earned_at: datetime, now: datetime) -> bool:
        return rule in WIN_RULES and now - earned_at <= REVERSAL_WINDOW


POLICY = CreditPolicy([OwnLeadQualifiedRule(), FastFirstReplyRule(), SaleRule()])
