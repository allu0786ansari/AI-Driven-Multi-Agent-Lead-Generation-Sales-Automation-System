"""Health check and webhook event inspection."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import __version__
from app.auth.deps import CurrentPrincipal, allow
from app.config import get_settings
from app.db.models import InboundEvent, MetaEvent
from app.db.session import get_db
from app.domain.roles import Permission
from app.llm.factory import get_llm_client
from app.ops import retention
from app.ops.health import SystemHealth
from app.ops.retention import RetentionPolicy
from app.router.dispatcher import registered_types

router = APIRouter(prefix="/api", tags=["system"])


def _last_backup() -> str | None:
    from app.backup import BackupError, list_backups

    try:
        latest = next(iter(list_backups()), None)
    except (BackupError, OSError):
        return None
    return latest.created_at.isoformat() if latest else None


@router.get("/health")
async def health(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    deep: Annotated[bool, Query(description="Also check that the LLM is reachable")] = False,
) -> dict[str, Any]:
    """For uptime monitors and Docker: 503 when the server cannot do its job (no database,
    or a stuck background worker). No sign-in; no details beyond the summary (Week 11)."""
    settings = get_settings()
    report = await run_in_threadpool(
        lambda: SystemHealth(db, getattr(request.app.state, "worker", None), settings).report(full=False)
    )
    db_check = report.check("database")
    worker_check = report.check("worker")
    result: dict[str, Any] = {
        "status": report.status,
        "version": __version__,
        "env": settings.app_env,
        "commit": settings.git_commit[:12],
        "database": "ok" if db_check and db_check.status == "ok" else "error",
        "worker": worker_check.status if worker_check else "unknown",
        "llm_provider": settings.llm_provider,
        "handlers": registered_types(),
        "last_backup": _last_backup(),
        "meta_feedback": "on" if settings.meta_feedback_enabled else "off",
    }
    if deep:
        llm_ok = await run_in_threadpool(get_llm_client().health)
        result["llm"] = "ok" if llm_ok else "unreachable or model not pulled"
        if not llm_ok and result["status"] == "ok":
            result["status"] = "degraded"
    if report.status == "down":
        response.status_code = 503
    return result


@router.get("/system/status", dependencies=[allow(Permission.SYSTEM_VIEW)])
async def system_status(
    request: Request,
    me: CurrentPrincipal,  # noqa: ARG001 - signed in, with the permission
    db: Annotated[Session, Depends(get_db)],
    deep: Annotated[bool, Query(description="Also time a request to the AI model")] = False,
) -> dict[str, Any]:
    """Every check in plain words, setup warnings and the newest errors (Settings -> System)."""
    settings = get_settings()
    report = await run_in_threadpool(
        lambda: SystemHealth(db, getattr(request.app.state, "worker", None), settings).report(full=True)
    )
    out = report.as_dict()
    if deep:
        started = time.monotonic()
        ok = await run_in_threadpool(get_llm_client().health)
        seconds = round(time.monotonic() - started, 2)
        if settings.llm_provider == "fake":
            detail = "Test model (no AI): replies are built from the product list"
        elif ok:
            detail = f"{settings.ollama_model} answered in {seconds} s"
        else:
            detail = f"{settings.ollama_model} at {settings.ollama_base_url} is not reachable or not pulled"
        out["checks"].append(
            {"key": "model", "label": "AI model", "status": "ok" if ok else "bad", "detail": detail}
        )
    return out


@router.get("/system/golive", dependencies=[allow(Permission.SYSTEM_VIEW)])
async def golive(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """The go-live checklist (Week 12, D-067): Meta, the server, the model, alerts, backups, the
    business. Calls Meta, the public address and the model, so it takes a few seconds."""
    from app.ops.golive import GoLiveCheck

    result = await run_in_threadpool(lambda: GoLiveCheck(db, me.business_id).run())
    db.commit()  # a check may create the push key pair on first use
    return result


@router.post("/system/retention-preview", dependencies=[allow(Permission.SETTINGS_VIEW)])
def retention_preview(
    body: RetentionPolicy, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> dict[str, int]:
    """What these Customer data settings would do on the next daily run (nothing is changed)."""
    return retention.preview(db, me.business_id, body)


class EventOut(BaseModel):
    id: str
    platform_event_id: str
    endpoint: str
    event_type: str
    status: str
    attempts: int
    error: str | None
    result_note: str | None  # what the handler did (Week 2); was missing from the API until Week 4
    trace_id: str
    received_at: datetime
    processed_at: datetime | None


class EventsResponse(BaseModel):
    counts_by_status: dict[str, int]
    events: list[EventOut]


@router.get("/events", response_model=EventsResponse, dependencies=[allow(Permission.SYSTEM_VIEW)])
def list_events(
    me: CurrentPrincipal,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    status: str | None = None,
) -> EventsResponse:
    """Recent webhook events for the logged-in business (newest first)."""
    # Events that arrived before any user existed have no business_id; show them too.
    scope = or_(InboundEvent.business_id == me.business_id, InboundEvent.business_id.is_(None))
    q = select(InboundEvent).where(scope)
    if status:
        q = q.where(InboundEvent.status == status)
    rows = db.scalars(q.order_by(InboundEvent.received_at.desc()).limit(limit)).all()
    counts = dict(
        db.execute(select(InboundEvent.status, func.count()).where(scope).group_by(InboundEvent.status)).all()
    )
    return EventsResponse(
        counts_by_status=counts,
        events=[EventOut.model_validate(r, from_attributes=True) for r in rows],
    )


class MetaEventOut(BaseModel):
    event_id: str
    lead_id: str
    kind: str  # crm | messaging
    stage: str
    event_name: str
    status: str  # queued | sent | logged | failed | cancelled
    attempts: int
    error: str | None
    created_at: datetime
    sent_at: datetime | None


class MetaEventsResponse(BaseModel):
    enabled: bool
    counts_by_status: dict[str, int]
    events: list[MetaEventOut]


@router.get("/meta-events", response_model=MetaEventsResponse, dependencies=[allow(Permission.SYSTEM_VIEW)])
def list_meta_events(
    me: CurrentPrincipal,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
) -> MetaEventsResponse:
    """Lead stages reported back to Meta (Conversions API), newest first (Week 6)."""
    rows = db.scalars(
        select(MetaEvent)
        .where(MetaEvent.business_id == me.business_id)
        .order_by(MetaEvent.created_at.desc())
        .limit(limit)
    ).all()
    counts = dict(
        db.execute(
            select(MetaEvent.status, func.count())
            .where(MetaEvent.business_id == me.business_id)
            .group_by(MetaEvent.status)
        ).all()
    )
    return MetaEventsResponse(
        enabled=get_settings().meta_feedback_enabled,
        counts_by_status=counts,
        events=[MetaEventOut.model_validate(r, from_attributes=True) for r in rows],
    )
