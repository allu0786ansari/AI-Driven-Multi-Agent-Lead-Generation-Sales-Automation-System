"""Lead endpoints for the dashboard (spec Section 3.2)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth.deps import CurrentPrincipal, allow, client_ip
from app.db.enums import Channel, LeadStatus, PricingCategory
from app.db.models import Lead, LeadActivity, LeadAssignment, Message, User
from app.db.session import get_db
from app.domain.assignment import LeastLoaded
from app.domain.audit import AuditAction
from app.domain.principal import Principal
from app.domain.roles import Permission
from app.leads import service
from app.leads.erase import erase_personal_data
from app.messaging.send_gate import Decision
from app.nurture.agent import next_follow_up
from app.nurture.config import get_config as get_nurture_config
from app.qualify.config import get_config as get_qualification_config
from app.repositories.credits import CreditRepository
from app.repositories.leads import LeadRepository, unassigned_condition
from app.services.assignment import AssignmentService
from app.services.audit import AuditService
from app.services.notifications import NotificationService

router = APIRouter(prefix="/api", tags=["leads"])

View = Literal["needs_you", "open", "closed", "all", "unassigned"]


class LeadSummary(BaseModel):
    lead_id: str
    name: str | None
    contact_phone: str | None
    source: str | None
    product_interest: str | None
    status: str
    qualification_score: int | None
    conversation_summary: str | None
    preferred_channel: str | None
    # Week 8 (D-045): owner and source
    assigned_user_id: str | None = None
    assigned_to: str | None = None  # the owner's name (or email)
    assigned_at: datetime | None = None
    sourced_by_user_id: str | None = None
    sourced_by: str | None = None  # whose own link brought the customer
    whatsapp_opt_in: bool
    opted_out: bool
    is_human_takeover: bool
    messaging_cost_estimate: Decimal
    created_at: datetime
    last_activity_at: datetime
    erased_at: datetime | None = None  # Week 5: personal data erased
    # Week 4: inbox extras
    last_message_text: str | None = None
    last_message_at: datetime | None = None
    last_message_direction: str | None = None
    last_message_sender: str | None = None
    last_message_channel: str | None = None
    unread_alerts: int = 0


class MessageOut(BaseModel):
    message_id: str
    channel: str
    direction: str
    sender: str
    text: str | None
    media_type: str
    template_name: str | None
    pricing_category: str | None
    delivery_status: str
    estimated_cost: Decimal
    error: str | None
    timestamp: datetime
    sent_at: datetime | None = None  # Week 11: when it actually went out (outbound)
    kind: str | None = None  # text | template | private_reply | public_reply | comment | message


class ActivityOut(BaseModel):
    activity_id: str
    actor: str
    kind: str
    detail: dict[str, Any]
    created_at: datetime


class ReplyOptionOut(BaseModel):
    channel: str
    free_text: bool
    templates: bool
    open_until: datetime | None
    reason: str
    label: str = ""  # "WhatsApp", "Instagram", ... (Week 9)


class FollowUpOut(BaseModel):
    due_at: datetime | None  # next follow-up, None if none is planned
    template: str | None
    sent: int  # follow-ups sent to this lead so far
    reason: str  # why none is planned


class AssignmentOut(BaseModel):
    created_at: datetime
    reason: str
    from_name: str | None
    to_name: str | None
    by_name: str | None  # None = the system (own link, deactivation)
    note: str


class CreditOut(BaseModel):
    entry_id: str
    created_at: datetime
    user_id: str
    user_name: str | None = None
    lead_id: str | None
    rule: str
    points: int
    reason: str
    reverses_entry_id: str | None
    policy_version: int


class LeadDetail(LeadSummary):
    contact_email: str | None
    source_detail: str | None
    meta_lead_id: str | None
    ad_id: str | None
    campaign_id: str | None
    ctwa_clid: str | None
    language: str | None
    opt_in_source: str | None
    opt_in_at: datetime | None
    opted_out_at: datetime | None
    service_window_expires_at: datetime | None
    free_entry_window_expires_at: datetime | None
    instagram_scoped_id: str | None
    messenger_scoped_id: str | None
    facebook_user_id: str | None
    qualify_slots: dict[str, Any]
    qualify_state: str | None
    score_rationale: str | None
    messages: list[MessageOut]
    activity: list[ActivityOut]
    reply_options: list[ReplyOptionOut]
    default_channel: str | None
    # Week 5
    opt_in_asked_at: datetime | None = None
    follow_up: FollowUpOut | None = None
    hot_feedback: bool | None = None  # salesperson agreed (True) / disagreed (False) with "hot"
    # Week 8
    assignments: list[AssignmentOut] = []
    credits: list[CreditOut] = []  # the credits this lead earned (admins: everyone's; others: their own)
    warm_threshold: int | None = None
    hot_threshold: int | None = None


def _get_lead(db: Session, me: Principal, lead_id: str) -> Lead:
    """The lead, if `me` may see it (a salesperson: only their own). Otherwise 404."""
    return LeadRepository(db, me).get_or_raise(lead_id)


def _names(db: Session, ids: set[str | None]) -> dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {u.user_id: u.name or u.email for u in db.scalars(select(User).where(User.user_id.in_(ids)))}


def _summaries(db: Session, rows: list[Lead]) -> list[LeadSummary]:
    names = _names(db, {r.assigned_user_id for r in rows} | {r.sourced_by_user_id for r in rows})
    out = []
    for r in rows:
        item = LeadSummary.model_validate(r, from_attributes=True)
        item.assigned_to = names.get(r.assigned_user_id or "")
        item.sourced_by = names.get(r.sourced_by_user_id or "")
        out.append(item)
    return out


def _filtered(
    repo: LeadRepository, view: View | None, status: str | None, channel: str | None, q: str | None,
    owner: str | None = None,
):  # noqa: ANN202  # fmt: skip
    query = repo.query()
    if view == "unassigned":  # the admin's queue: open, unowned leads that can still be given out
        query = query.where(unassigned_condition())
    if owner and repo.sees_everything:
        query = query.where(Lead.assigned_user_id == owner)
    if view == "needs_you":
        query = query.where(service.needs_you_condition())
    elif view == "open":
        query = query.where(Lead.status.not_in(service.CLOSED_STATUSES))
    elif view == "closed":
        query = query.where(Lead.status.in_(service.CLOSED_STATUSES))
    if status:
        query = query.where(Lead.status == status)
    if channel:
        query = query.where(Lead.preferred_channel == channel)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.where(
            or_(
                Lead.name.ilike(like),
                Lead.contact_phone.ilike(like),
                Lead.contact_email.ilike(like),
                Lead.product_interest.ilike(like),
                Lead.conversation_summary.ilike(like),
            )
        )
    return query


@router.get("/leads", response_model=list[LeadSummary], dependencies=[allow(Permission.LEADS_VIEW)])
def list_leads(
    me: CurrentPrincipal,
    db: Annotated[Session, Depends(get_db)],
    view: View | None = None,
    status: str | None = None,
    channel: str | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    owner: Annotated[str | None, Query(description="Admins: one salesperson's leads (user_id)")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[LeadSummary]:
    """Leads you can see, most recent activity first. view: needs_you | open | closed | all | unassigned.

    A salesperson sees only the leads they own; admins see all and the unassigned queue.
    """
    repo = LeadRepository(db, me)
    rows = db.scalars(
        _filtered(repo, view, status, channel, q, owner)
        .order_by(Lead.last_activity_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    ids = [r.lead_id for r in rows]
    latest = service.latest_messages(db, ids)
    unread = NotificationService(db, me).unread_by_lead(ids)
    out = []
    for r, item in zip(rows, _summaries(db, list(rows)), strict=True):
        m = latest.get(r.lead_id)
        if m is not None:
            item.last_message_text = m.text or (f"<{m.media_type}>" if m.media_type != "none" else None)
            item.last_message_at = m.timestamp
            item.last_message_direction = m.direction
            item.last_message_sender = m.sender
            item.last_message_channel = m.channel
        item.unread_alerts = unread.get(r.lead_id, 0)
        out.append(item)
    return out


@router.get("/leads/counts", dependencies=[allow(Permission.LEADS_VIEW)])
def lead_counts(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> dict[str, int]:
    """Numbers for the inbox tabs (of the leads you can see)."""
    repo = LeadRepository(db, me)
    by_status = dict(
        db.execute(
            repo.query().with_only_columns(Lead.status, func.count()).group_by(Lead.status).order_by(None)
        ).all()
    )

    def count(cond) -> int:  # noqa: ANN001
        return repo.count_where(cond)

    total = sum(by_status.values())
    closed = sum(by_status.get(s, 0) for s in service.CLOSED_STATUSES)
    return {
        "all": total,
        "needs_you": count(service.needs_you_condition()),
        "open": total - closed,
        "closed": closed,
        "takeover": count(Lead.is_human_takeover.is_(True)),
        "unassigned": count(unassigned_condition()) if repo.sees_everything else 0,
        **{s.value: by_status.get(s.value, 0) for s in LeadStatus},
    }


@router.get("/leads/{lead_id}", response_model=LeadDetail, dependencies=[allow(Permission.LEADS_VIEW)])
def get_lead(lead_id: str, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> LeadDetail:
    lead = _get_lead(db, me, lead_id)
    messages = db.scalars(select(Message).where(Message.lead_id == lead_id).order_by(Message.timestamp)).all()
    activity = db.scalars(
        select(LeadActivity).where(LeadActivity.lead_id == lead_id).order_by(LeadActivity.created_at)
    ).all()
    qualification = get_qualification_config(db, me.business_id)
    data = _summaries(db, [lead])[0].model_dump()
    data["unread_alerts"] = NotificationService(db, me).unread_by_lead([lead_id]).get(lead_id, 0)
    skip = {
        "messages", "activity", "reply_options", "default_channel", "follow_up", "hot_feedback",
        "assignments", "credits", "warm_threshold", "hot_threshold",
    }  # fmt: skip
    extra = {k: getattr(lead, k) for k in LeadDetail.model_fields if k not in data and k not in skip}
    out_messages = []
    for m in messages:
        item = MessageOut.model_validate(m, from_attributes=True)
        item.kind = "comment" if m.media_type == "comment" else (m.payload or {}).get("type")
        out_messages.append(item)
    return LeadDetail(
        **data,
        **extra,
        messages=out_messages,
        activity=[ActivityOut.model_validate(a, from_attributes=True) for a in activity],
        reply_options=[ReplyOptionOut(**vars(o)) for o in service.reply_options(db, lead)],
        default_channel=service.default_channel(db, lead),
        follow_up=FollowUpOut(**vars(next_follow_up(db, lead, get_nurture_config(db, me.business_id)))),
        hot_feedback=service.hot_feedback(activity),
        assignments=_assignment_history(db, lead_id),
        credits=_lead_credits(db, me, lead_id),
        warm_threshold=qualification.warm_threshold,
        hot_threshold=qualification.hot_threshold,
    )


def _assignment_history(db: Session, lead_id: str) -> list[AssignmentOut]:
    rows = db.scalars(
        select(LeadAssignment).where(LeadAssignment.lead_id == lead_id).order_by(LeadAssignment.created_at)
    ).all()
    names = _names(
        db,
        {r.from_user_id for r in rows} | {r.to_user_id for r in rows} | {r.assigned_by_user_id for r in rows},
    )
    return [
        AssignmentOut(
            created_at=r.created_at, reason=r.reason, note=r.note,
            from_name=names.get(r.from_user_id or ""), to_name=names.get(r.to_user_id or ""),
            by_name=names.get(r.assigned_by_user_id or ""),
        )
        for r in rows
    ]  # fmt: skip


def _lead_credits(db: Session, me: Principal, lead_id: str) -> list[CreditOut]:
    rows = CreditRepository(db, me.business_id).for_lead(lead_id)
    if not me.can(Permission.PERFORMANCE_TEAM):
        rows = [r for r in rows if r.user_id == me.user_id]
    names = _names(db, {r.user_id for r in rows})
    return [
        CreditOut.model_validate(r, from_attributes=True).model_copy(
            update={"user_name": names.get(r.user_id)}
        )
        for r in rows
    ]


class LeadPatch(BaseModel):
    """Status and name. Ownership changes only through POST /leads/{id}/assign (admins)."""

    status: LeadStatus | None = None
    name: str | None = Field(default=None, max_length=255)


@router.patch("/leads/{lead_id}", response_model=LeadSummary, dependencies=[allow(Permission.LEADS_WORK)])
def update_lead(
    lead_id: str, patch: LeadPatch, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> LeadSummary:
    """Change status (e.g. contacted, converted, lost) or the name."""
    lead = _get_lead(db, me, lead_id)
    fields = patch.model_fields_set
    if "status" in fields and patch.status is not None:
        service.set_status(db, lead, patch.status, me)
    if "name" in fields and patch.name:
        lead.name = patch.name.strip()
    db.commit()
    return _summaries(db, [lead])[0]


class AssignIn(BaseModel):
    user_id: str | None  # None: back to the Unassigned queue
    note: str = Field(default="", max_length=500)


@router.post(
    "/leads/{lead_id}/assign", response_model=LeadSummary, dependencies=[allow(Permission.LEADS_ASSIGN)]
)
def assign_lead(
    lead_id: str,
    body: AssignIn,
    me: CurrentPrincipal,
    db: Annotated[Session, Depends(get_db)],
    request: Request,
) -> LeadSummary:
    """Give the lead to a salesperson, move it, or put it back in the queue (admins).

    409 if the salesperson is at their open-lead limit. Recorded in the lead's history,
    its activity and the audit log; the salesperson gets an alert.
    """
    lead = AssignmentService(db, me, client_ip(request)).assign(lead_id, body.user_id, body.note)
    db.commit()
    return _summaries(db, [lead])[0]


class AssigneeOut(BaseModel):
    user_id: str
    name: str
    email: str
    open_leads: int
    limit: int
    has_room: bool
    suggested: bool


@router.get(
    "/leads-assignees", response_model=list[AssigneeOut], dependencies=[allow(Permission.LEADS_ASSIGN)]
)
def assignees(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> list[AssigneeOut]:
    """Active salespeople with their open leads and limit; `suggested` = the most room left."""
    svc = AssignmentService(db, me)
    people = svc.assignees()
    best = LeastLoaded().suggest(people)
    return [
        AssigneeOut(**vars(a), has_room=a.has_room, suggested=best is not None and a.user_id == best.user_id)
        for a in people
    ]


@router.post(
    "/leads/{lead_id}/takeover", response_model=LeadSummary, dependencies=[allow(Permission.LEADS_WORK)]
)
def take_over(lead_id: str, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> LeadSummary:
    """You handle this conversation; the assistant stops replying to this lead."""
    lead = _get_lead(db, me, lead_id)
    service.take_over(db, lead, me)
    db.commit()
    return _summaries(db, [lead])[0]


@router.post(
    "/leads/{lead_id}/release", response_model=LeadSummary, dependencies=[allow(Permission.LEADS_WORK)]
)
def release(lead_id: str, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> LeadSummary:
    """Hand the conversation back to the assistant; it answers the customer's next message."""
    lead = _get_lead(db, me, lead_id)
    service.release(db, lead, me)
    db.commit()
    return _summaries(db, [lead])[0]


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    params: list[str] = Field(default_factory=list, max_length=10)
    category: Literal["marketing", "utility"] = "marketing"


class ManualMessageIn(BaseModel):
    channel: Channel | None = None  # default: where the customer last wrote
    text: str | None = Field(default=None, max_length=4096)
    template: TemplateIn | None = None
    client_message_id: str = Field(default_factory=lambda: uuid.uuid4().hex, max_length=64)

    @model_validator(mode="after")
    def _one(self) -> ManualMessageIn:
        has_text = bool(self.text and self.text.strip())
        if has_text == (self.template is not None):
            raise ValueError("Send either text or a template")
        return self


class ManualMessageOut(BaseModel):
    decision: str  # queued | needs_template | blocked
    reason: str
    message: MessageOut | None = None


@router.post(
    "/leads/{lead_id}/message", response_model=ManualMessageOut, dependencies=[allow(Permission.LEADS_WORK)]
)
def send_message(
    lead_id: str,
    body: ManualMessageIn,
    request: Request,
    me: CurrentPrincipal,
    db: Annotated[Session, Depends(get_db)],
) -> ManualMessageOut:
    """Send your own message. Uses the same rules as the assistant (24h windows, opt-out, templates).

    Replying takes the conversation over from the assistant. Repeating a request
    with the same client_message_id never sends twice.
    """
    lead = _get_lead(db, me, lead_id)
    channel = body.channel or service.default_channel(db, lead) or Channel.WHATSAPP
    t = body.template
    result = service.send_manual(
        db, lead, me, channel, body.client_message_id,
        text=body.text,
        template_name=t.name if t else None,
        template_params=t.params if t else None,
        template_category=PricingCategory(t.category) if t else PricingCategory.MARKETING,
    )  # fmt: skip
    db.commit()
    if result.decision == Decision.QUEUED:
        worker = getattr(request.app.state, "worker", None)
        if worker is not None:
            worker.wake()  # send right away instead of at the next poll
    msg = None
    if result.message is not None:
        msg = MessageOut.model_validate(result.message, from_attributes=True)
        msg.kind = (result.message.payload or {}).get("type")
    return ManualMessageOut(decision=result.decision, reason=result.reason, message=msg)


class EraseOut(BaseModel):
    erased_at: datetime
    messages: int
    events: int
    alerts: int
    cancelled: int


@router.delete(
    "/leads/{lead_id}/personal-data", response_model=EraseOut, dependencies=[allow(Permission.LEADS_ERASE)]
)
def erase(lead_id: str, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> EraseOut:
    """Erase the customer's personal data (on their request). Cannot be undone.

    Keeps an anonymous row (source, product, score, status, dates, costs) for analytics.
    """
    lead = _get_lead(db, me, lead_id)
    if lead.erased_at is not None:
        raise HTTPException(status_code=409, detail="Personal data was already erased")
    result = erase_personal_data(db, lead, me)
    AuditService(db, me).record(AuditAction.LEAD_ERASED, target_type="lead", target_id=lead.lead_id)
    db.commit()
    return EraseOut(erased_at=lead.erased_at, **vars(result))


@router.get("/leads/{lead_id}/export", dependencies=[allow(Permission.LEADS_ERASE)])
def export_customer_data(
    lead_id: str, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> Response:
    """Everything held about this customer, as a JSON file (Week 13, D-074): for a customer who asks
    for a copy of their data (DPDP Act right of access). Admins only; audited."""
    from app.privacy import customer_copy

    lead = _get_lead(db, me, lead_id)
    data = customer_copy(db, lead)
    AuditService(db, me).record(AuditAction.LEAD_EXPORTED, target_type="lead", target_id=lead.lead_id)
    db.commit()
    name = f"customer-data-{lead.lead_id[:8]}.json"
    return Response(
        json.dumps(data, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


class FeedbackIn(BaseModel):
    agree: bool  # does the salesperson agree with the "hot" label?


@router.post(
    "/leads/{lead_id}/feedback", response_model=LeadSummary, dependencies=[allow(Permission.LEADS_WORK)]
)
def hot_label_feedback(
    lead_id: str, body: FeedbackIn, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> LeadSummary:
    """Record whether this lead really is hot (measures proposal target: >= 80% agreement)."""
    lead = _get_lead(db, me, lead_id)
    service.record(
        db, lead, me, "feedback", agree=body.agree, status=lead.status, score=lead.qualification_score
    )
    db.commit()
    return _summaries(db, [lead])[0]
