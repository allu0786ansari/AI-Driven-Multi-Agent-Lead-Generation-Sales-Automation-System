"""Who owns a lead, and who may be given one (Week 8, D-045). Pure logic, no database."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator


class AssignReason(StrEnum):
    MANUAL = "manual"  # an admin gave an unassigned lead to a salesperson
    REASSIGN = "reassign"  # an admin moved it from one salesperson to another
    UNASSIGN = "unassign"  # an admin put it back in the queue
    REFERRAL = "referral"  # the customer came through the salesperson's own link
    OWNER_DEACTIVATED = "owner_deactivated"  # the owner's account was switched off
    OWNER_NOT_SALESPERSON = "owner_not_salesperson"  # the owner was made an admin
    OWNER_DELETED = "owner_deleted"  # the owner's account was deleted (Week 14)
    MIGRATED = "migrated"  # from the Week 1-7 free-text "assigned to"


class AssignmentConfig(BaseModel):
    """Business setting "assignment" (admins change it in Settings; every change is audited)."""

    max_open_leads: int = Field(default=15, ge=1, le=500)  # per salesperson, unless set on the person
    work_from_hour: int = Field(default=10, ge=0, le=23)  # business time zone
    work_until_hour: int = Field(default=19, ge=1, le=24)

    @model_validator(mode="after")
    def _hours(self) -> AssignmentConfig:
        if self.work_from_hour >= self.work_until_hour:
            raise ValueError("Working hours must start before they end")
        return self


@dataclass(frozen=True)
class Assignee:
    """A salesperson as the admin sees them when assigning."""

    user_id: str
    name: str
    email: str
    open_leads: int
    limit: int

    @property
    def has_room(self) -> bool:
        return self.open_leads < self.limit


class CapacityRule:
    """An admin may give a lead only to someone below their open-lead limit.

    A customer arriving through a salesperson's own link is never refused: it
    counts towards the limit but is not blocked by it.
    """

    @staticmethod
    def check(assignee: Assignee) -> str | None:
        if assignee.has_room:
            return None
        who = assignee.name or assignee.email
        return (
            f"{who} already has {assignee.open_leads} open leads (limit {assignee.limit}). "
            "Give it to someone else, or raise the limit on the Team page."
        )


class SuggestionStrategy(ABC):
    """Which salesperson the dashboard suggests to the admin. A suggestion only; the admin decides."""

    @abstractmethod
    def suggest(self, assignees: list[Assignee]) -> Assignee | None: ...


class LeastLoaded(SuggestionStrategy):
    """The person with the most room left; ties go to the fewest open leads, then by name."""

    def suggest(self, assignees: list[Assignee]) -> Assignee | None:
        candidates = [a for a in assignees if a.has_room]
        if not candidates:
            return None
        return min(candidates, key=lambda a: (-(a.limit - a.open_leads), a.open_leads, a.name or a.email))


def working_clock_start(when: datetime, config: AssignmentConfig, tz: ZoneInfo) -> datetime:
    """`when`, or the start of the next working hour (a lead given at night starts its clock at 10:00)."""
    aware = when if when.tzinfo else when.replace(tzinfo=ZoneInfo("UTC"))
    local = aware.astimezone(tz)
    if config.work_from_hour <= local.hour < config.work_until_hour:
        return aware
    start = local.replace(hour=config.work_from_hour, minute=0, second=0, microsecond=0)
    if local.hour >= config.work_until_hour:
        start += timedelta(days=1)
    return start.astimezone(ZoneInfo("UTC"))
