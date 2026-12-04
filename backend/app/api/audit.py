"""The audit log for admins (Week 7 API; Week 10: filters, plain words, CSV, chain check - D-054)."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.deps import CurrentPrincipal, Db, allow
from app.config import get_settings
from app.db.base import utcnow
from app.db.models import AuditEvent, Lead, User
from app.domain.audit import CATEGORIES, LABELS, category_of, describe
from app.domain.roles import Permission
from app.services.audit import AuditService
from app.services.audit_chain import AuditChain
from app.services.settings_registry import SETTINGS

router = APIRouter(prefix="/api/audit", tags=["audit"], dependencies=[allow(Permission.AUDIT_VIEW)])

EXPORT_LIMIT = 10_000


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
    # Week 10
    seq: int | None = None  # its number in the chain (None for a few seconds after it happens)
    category: str = "other"
    label: str = ""
    target_name: str | None = None
    summary: str = ""


class Filters:
    """Query parameters shared by the list and the CSV export."""

    def __init__(
        self,
        category: Annotated[
            str | None, Query(description="sign_in | team | settings | catalog | leads | alerts")
        ] = None,
        action: Annotated[str | None, Query(description='e.g. "team" or "auth.login_failed"')] = None,
        actor_user_id: str | None = None,
        target_id: Annotated[str | None, Query(description="everything about one lead or person")] = None,
        from_date: Annotated[date | None, Query(description="first day, in the business time zone")] = None,
        to_date: Annotated[date | None, Query(description="last day, included")] = None,
    ) -> None:
        if category and category not in CATEGORIES:
            raise HTTPException(status_code=422, detail=f"Unknown category: {category}")
        self.action = action or (CATEGORIES[category][1] if category else None)
        self.actor_user_id = actor_user_id
        self.target_id = target_id
        tz = ZoneInfo(get_settings().business_timezone)
        self.since = datetime.combine(from_date, time.min, tz) if from_date else None
        self.until = datetime.combine(to_date + timedelta(days=1), time.min, tz) if to_date else None


def _present(db: Session, rows: list[AuditEvent]) -> list[AuditOut]:
    """Add names and one line in plain words; looks names up for the whole page at once."""
    user_ids = {r.target_id for r in rows if r.target_type == "user" and r.target_id}
    lead_ids = {r.target_id for r in rows if r.target_type == "lead" and r.target_id}
    users = {
        uid: name or email
        for uid, name, email in db.execute(
            select(User.user_id, User.name, User.email).where(User.user_id.in_(user_ids))
        ).all()
    }  # fmt: skip
    leads = {
        lid: ("an erased customer" if erased else f"{name or 'a customer'}'s lead")
        for lid, name, erased in db.execute(
            select(Lead.lead_id, Lead.name, Lead.erased_at).where(Lead.lead_id.in_(lead_ids))
        ).all()
    }  # fmt: skip
    titles = {s.key: s.title for s in SETTINGS}
    out = []
    for r in rows:
        target = users.get(r.target_id) if r.target_type == "user" else leads.get(r.target_id)
        if r.target_type == "setting":
            target = r.target_id
        out.append(
            AuditOut.model_validate(r, from_attributes=True).model_copy(
                update={
                    "category": category_of(r.action),
                    "label": LABELS.get(r.action, r.action),
                    "target_name": titles.get(r.target_id, r.target_id)
                    if r.target_type == "setting"
                    else target,
                    "summary": describe(r.action, r.actor, r.detail, target, titles),
                }
            )
        )
    return out


@router.get("", response_model=list[AuditOut])
def list_audit(
    me: CurrentPrincipal,
    db: Db,
    f: Annotated[Filters, Depends()],
    before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AuditOut]:
    """Newest first. Page back with `before` = the created_at of the last row you have."""
    rows = AuditService(db, me).latest(
        action=f.action, actor_user_id=f.actor_user_id, target_id=f.target_id,
        since=f.since, until=f.until, before=before, limit=limit,
    )  # fmt: skip
    return _present(db, rows)


class Meta(BaseModel):
    categories: list[dict[str, str]]
    actions: list[dict[str, str]]
    people: list[dict[str, str]]  # everyone who has been in the team, for the "who" filter


@router.get("/meta", response_model=Meta)
def audit_meta(me: CurrentPrincipal, db: Db) -> Meta:
    people = db.execute(
        select(User.user_id, User.name, User.email)
        .where(User.business_id == me.business_id)
        .order_by(User.email)
    ).all()
    return Meta(
        categories=[{"key": k, "label": label} for k, (label, _) in CATEGORIES.items()],
        actions=[
            {"action": str(a), "label": label, "category": category_of(a)} for a, label in LABELS.items()
        ],
        people=[{"user_id": uid, "name": name or email} for uid, name, email in people],
    )


@router.get("/export")
def export_audit(me: CurrentPrincipal, db: Db, f: Annotated[Filters, Depends()]) -> Response:
    """The filtered log as CSV (newest first, up to 10,000 entries), for keeping or for an auditor."""
    rows = AuditService(db, me).latest(
        action=f.action, actor_user_id=f.actor_user_id, target_id=f.target_id,
        since=f.since, until=f.until, limit=EXPORT_LIMIT,
    )  # fmt: skip
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["time (UTC)", "number", "who", "what", "description", "about", "ip", "entry hash"])
    for r in _present(db, rows):
        w.writerow(
            [
                r.created_at.isoformat(), r.seq or "", r.actor, r.label, r.summary,
                r.target_name or r.target_id or "", r.ip or "",
                db.get(AuditEvent, r.audit_id).entry_hash or "",
            ]
        )  # fmt: skip
    day = utcnow().date().isoformat()
    return Response(
        content=("﻿" + out.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="audit-log-{day}.csv"'},
    )


class ChainOut(BaseModel):
    intact: bool
    checked: int
    unsealed: int
    head_seq: int | None
    head_hash: str | None
    problem: str | None
    problem_seq: int | None
    problem_audit_id: str | None


@router.get("/verify", response_model=ChainOut)
def verify_audit(me: CurrentPrincipal, db: Db) -> ChainOut:
    """Check that no entry was changed or deleted behind the dashboard's back (D-054)."""
    chain = AuditChain(db, me.business_id)
    try:
        chain.seal()  # include the last few seconds' entries
        db.commit()
    except IntegrityError:  # the worker sealed them at the same moment; check what is there
        db.rollback()
    return ChainOut(**vars(chain.verify()))
