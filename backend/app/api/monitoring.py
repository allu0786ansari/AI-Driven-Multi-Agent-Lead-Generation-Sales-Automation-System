"""Error tracking and performance monitoring (Week 14, D-079, D-080).

POST  /api/client-errors       a crash or unhandled error in the dashboard (no sign-in needed:
                               the sign-in pages can fail too)
POST  /api/client-metrics      page-load measures from the browser (sendBeacon: no headers)
GET   /api/system/errors       grouped errors (system.view)
GET   /api/system/errors/{id}  one group with its newest occurrences
PATCH /api/system/errors/{id}  resolved / ignored / open (settings.manage; audited)
GET   /api/system/performance  response times, slowest routes, worker, model, page loads
GET   /metrics                 Prometheus text format, with METRICS_TOKEN (404 without one)
"""

from __future__ import annotations

import hmac
import re
import time
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.auth.deps import CurrentPrincipal, Db, allow, client_ip
from app.auth.security import decode_access_token
from app.config import get_settings
from app.db.base import utcnow
from app.db.enums import EventStatus
from app.db.models import ErrorEvent, ErrorGroup, InboundEvent
from app.domain.audit import AuditAction
from app.domain.errors import NotFound, RuleViolation
from app.domain.roles import Permission
from app.ops import perf, tracking
from app.ops.perf import RECORDER, VITALS
from app.ops.tracking import TRACKER
from app.services.audit import AuditService
from app.services.sessions import device_label

router = APIRouter(tags=["monitoring"])


# ------------------------------------------------------------------ helpers


def route_name(scope: Scope) -> str:
    """'GET /api/leads/{lead_id}' - the route's pattern, so IDs don't make a route per lead."""
    route = scope.get("route")
    path = getattr(route, "path", None) or scope.get("path", "")
    return f"{scope.get('method', '')} {path}".strip()


def user_of_request(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    try:
        return decode_access_token(auth[7:]).subject
    except Exception:  # noqa: BLE001 - an invalid token just means "unknown person"
        return None


class PerfMiddleware:
    """Times every /api and /webhooks request until its last byte is sent (pure ASGI)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or not path.startswith(("/api/", "/webhooks/"))
            or path == "/api/client-metrics"
        ):
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500

        async def timed_send(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                RECORDER.observe(
                    "http", route_name(scope), (time.perf_counter() - started) * 1000, error=status >= 500
                )

        await self.app(scope, receive, timed_send)


# ------------------------------------------------------------------ from the browser


class ClientErrorIn(BaseModel):
    kind: str = Field(default="Error", max_length=120)
    message: str = Field(max_length=2000)
    stack: str = Field(default="", max_length=10_000)
    component_stack: str = Field(default="", max_length=5_000)
    page: str = Field(default="", max_length=300)


class Accepted(BaseModel):
    accepted: bool


_ID_SEGMENT = re.compile(r"/[0-9a-f]{8}-[0-9a-f-]{27,}|/[0-9a-f]{16,}|/\d+", re.I)


def _page(path: str) -> str:
    """'/leads/3f2a...' -> '/leads/:id' (no customer IDs in the error list)."""
    return _ID_SEGMENT.sub("/:id", path.split("?")[0].split("#")[0])[:300]


@router.post("/api/client-errors", response_model=Accepted, status_code=202)
def client_error(body: ClientErrorIn, request: Request) -> Accepted:
    """A dashboard error. Grouped with the others; a new kind alerts the admins."""
    ok = TRACKER.capture_browser(
        kind=body.kind,
        message=body.message,
        stack=body.stack,
        component_stack=body.component_stack,
        page=_page(body.page),
        device=device_label(request.headers.get("user-agent")),
        user_id=user_of_request(request),
    )
    return Accepted(accepted=ok)


class ClientMetricsIn(BaseModel):
    page: str = Field(default="", max_length=300)
    vitals: dict[str, float] = Field(default_factory=dict, max_length=10)


@router.post("/api/client-metrics", status_code=204)
def client_metrics(body: ClientMetricsIn) -> Response:
    """Page-load measures (sent with navigator.sendBeacon when the page is hidden)."""
    page = _page(body.page) or "/"
    for name, value in body.vitals.items():
        if name not in VITALS:
            continue
        v = value * 1000 if name == "CLS" else value
        if 0 <= v <= 120_000:
            RECORDER.observe("vital", f"{name} {page}", v)
    return Response(status_code=204)


# ------------------------------------------------------------------ errors (admins)


def flush_now(db: Db) -> None:
    """Write what is waiting in memory (the worker does it every 15 s; a page shouldn't wait)."""
    from app.ops.jobs import record_monitoring

    record_monitoring(db)
    db.commit()


class ErrorGroupOut(BaseModel):
    group_id: str
    source: str
    kind: str
    message: str
    location: str
    status: str
    count: int
    users_affected: int
    first_seen_at: datetime
    last_seen_at: datetime
    first_release: str
    last_release: str
    resolved_at: datetime | None
    resolved_by: str | None
    regressed_at: datetime | None


class ErrorsOut(BaseModel):
    groups: list[ErrorGroupOut]
    counts: dict[str, int]  # open, resolved, ignored
    last_24h: int  # occurrences in the last 24 hours (all groups)


@router.get("/api/system/errors", response_model=ErrorsOut, dependencies=[allow(Permission.SYSTEM_VIEW)])
def list_errors(
    db: Db,
    status: Literal["open", "resolved", "ignored", "all"] = "open",
    source: Literal["server", "worker", "browser", "all"] = "all",
    limit: int = Query(default=100, ge=1, le=500),
) -> ErrorsOut:
    flush_now(db)
    q = select(ErrorGroup).order_by(ErrorGroup.last_seen_at.desc()).limit(limit)
    if status != "all":
        q = q.where(ErrorGroup.status == status)
    if source != "all":
        q = q.where(ErrorGroup.source == source)
    counts = dict(db.execute(select(ErrorGroup.status, func.count()).group_by(ErrorGroup.status)).all())
    recent = db.scalar(
        select(func.count()).select_from(ErrorEvent).where(ErrorEvent.at > utcnow() - timedelta(days=1))
    )
    return ErrorsOut(
        groups=[ErrorGroupOut(**tracking.summary(g)) for g in db.scalars(q)],
        counts={k: counts.get(k, 0) for k in tracking.STATUSES},
        last_24h=recent or 0,
    )


class ErrorEventOut(BaseModel):
    at: datetime
    trace_id: str
    user_id: str | None
    user_name: str | None = None
    release: str
    where: str
    device: str
    detail: str


class ErrorDetailOut(ErrorGroupOut):
    events: list[ErrorEventOut]


def _group(db: Db, group_id: str) -> ErrorGroup:
    group = db.get(ErrorGroup, group_id)
    if group is None:
        raise NotFound("No such error")
    return group


@router.get(
    "/api/system/errors/{group_id}",
    response_model=ErrorDetailOut,
    dependencies=[allow(Permission.SYSTEM_VIEW)],
)
def error_detail(group_id: str, me: CurrentPrincipal, db: Db) -> ErrorDetailOut:
    from app.db.models import User

    flush_now(db)
    group = _group(db, group_id)
    events = db.scalars(
        select(ErrorEvent).where(ErrorEvent.group_id == group_id).order_by(ErrorEvent.at.desc()).limit(50)
    ).all()
    ids = {e.user_id for e in events if e.user_id}
    names = {
        u.user_id: u.name or u.email
        for u in db.scalars(select(User).where(User.user_id.in_(ids), User.business_id == me.business_id))
    }
    return ErrorDetailOut(
        **tracking.summary(group),
        events=[
            ErrorEventOut(
                at=e.at,
                trace_id=e.trace_id,
                user_id=e.user_id,
                user_name=names.get(e.user_id or ""),
                release=e.release,
                where=e.where,
                device=e.device,
                detail=e.detail,
            )
            for e in events
        ],  # fmt: skip
    )


class ErrorStatusIn(BaseModel):
    status: Literal["open", "resolved", "ignored"]


@router.patch(
    "/api/system/errors/{group_id}",
    response_model=ErrorGroupOut,
    dependencies=[allow(Permission.SETTINGS_MANAGE)],
)
def set_error_status(
    group_id: str, body: ErrorStatusIn, me: CurrentPrincipal, db: Db, request: Request
) -> ErrorGroupOut:
    """Resolved: alert again if it comes back. Ignored: keep counting, never alert."""
    group = _group(db, group_id)
    if group.status == body.status:
        raise RuleViolation(f"It is already {body.status}")
    group.status = body.status
    group.resolved_at = utcnow() if body.status == "resolved" else None
    group.resolved_by = (me.name or me.email) if body.status == "resolved" else None
    AuditService(db, me, client_ip(request)).record(
        AuditAction.ERROR_STATUS_CHANGED, target_type="error", target_id=group.group_id,
        status=body.status, message=group.message[:120],
    )  # fmt: skip
    db.commit()
    return ErrorGroupOut(**tracking.summary(group))


# ------------------------------------------------------------------ performance (admins)


def _vitals(by: dict[str, perf.Stats]) -> list[dict[str, Any]]:
    merged: dict[str, perf.Stats] = {}
    pages: dict[str, dict[str, perf.Stats]] = {}
    for key, s in by.items():
        name, _, page = key.partition(" ")
        merged.setdefault(name, perf.Stats()).merge(s)
        pages.setdefault(name, {})[page] = s
    out = []
    for name in VITALS:
        s = merged.get(name, perf.Stats())
        p75 = s.percentile(75)
        scale = 1000 if name == "CLS" else 1
        worst = sorted(pages.get(name, {}).items(), key=lambda kv: -(kv[1].percentile(75) or 0))[:3]
        out.append(
            {
                "name": name,
                "count": s.count,
                "p75": None if p75 is None else round(min(p75, s.maximum) / scale, 3),
                "rating": perf.vital_rating(name, None if p75 is None else min(p75, s.maximum)),
                "good": perf.VITAL_THRESHOLDS[name][0] / scale,
                "poor": perf.VITAL_THRESHOLDS[name][1] / scale,
                "worst_pages": [
                    {
                        "page": p,
                        "p75": round(min(st.percentile(75) or 0, st.maximum) / scale, 3),
                        "count": st.count,
                    }
                    for p, st in worst
                ],
            }
        )
    return out


def _table(by: dict[str, perf.Stats], min_count: int = 1, top: int = 20) -> list[dict[str, Any]]:
    rows = [{"name": n, **s.summary()} for n, s in by.items() if s.count >= min_count]
    return sorted(rows, key=lambda r: -(r["p95"] or 0))[:top]


@router.get("/api/system/performance", dependencies=[allow(Permission.SYSTEM_VIEW)])
def performance(db: Db, hours: int = Query(default=24, ge=1, le=720)) -> dict[str, Any]:
    flush_now(db)
    now = utcnow()
    since = now - timedelta(hours=hours)
    step = timedelta(minutes=5) if hours <= 6 else timedelta(hours=1) if hours <= 72 else timedelta(hours=6)
    # Slots start on round times (10:05, 11:00 ...), so the chart's labels read naturally.
    step_s = int(step.total_seconds())
    since = datetime.fromtimestamp(since.timestamp() - since.timestamp() % min(step_s, 3600), tz=since.tzinfo)
    http = perf.by_name(db, "http", since)
    total = perf.Stats()
    for s in http.values():
        total.merge(s)
    oldest = db.scalar(
        select(func.min(InboundEvent.received_at)).where(
            InboundEvent.status.in_([EventStatus.PENDING, EventStatus.RETRY, EventStatus.PROCESSING])
        )
    )
    pending = db.scalar(
        select(func.count())
        .select_from(InboundEvent)
        .where(InboundEvent.status.in_([EventStatus.PENDING, EventStatus.RETRY, EventStatus.PROCESSING]))
    )
    settings = get_settings()
    return {
        "hours": hours,
        "since": since,
        "slow_ms": settings.perf_slow_ms,
        "http": total.summary(),
        "series": perf.series(db, "http", since, step, now),
        "routes": _table(http, min_count=3),
        "jobs": _table(perf.by_name(db, "job", since)),
        "model": _table(perf.by_name(db, "model", since)),
        "vitals": _vitals(perf.by_name(db, "vital", since)),
        "queue": {
            "pending": pending or 0,
            "oldest_waiting_seconds": int((now - oldest).total_seconds()) if oldest else 0,
        },
    }


# ------------------------------------------------------------------ Prometheus


def _labels(**kv: str) -> str:
    return "{" + ",".join(f'{k}="{v.replace(chr(92), "").replace(chr(34), "")}"' for k, v in kv.items()) + "}"


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request, db: Db) -> Response:
    """For Prometheus / Grafana / Grafana Cloud. `Authorization: Bearer <METRICS_TOKEN>`."""
    token = get_settings().metrics_token
    given = request.headers.get("authorization", "")[7:]
    if not token:
        raise NotFound("Not found")
    if not hmac.compare_digest(given.encode(), token.encode()):
        return Response("unauthorized\n", status_code=401, media_type="text/plain")
    lines = [
        "# HELP leaddesk_duration_seconds How long requests, worker steps, model calls and page loads take.",
        "# TYPE leaddesk_duration_seconds histogram",
    ]
    for (kind, name), s in sorted(RECORDER.lifetime().items()):
        if kind == "vital":
            continue
        acc = 0
        for bound, n in zip(perf.HISTOGRAM_BOUNDS, s.buckets, strict=False):
            acc += n
            lines.append(
                f"leaddesk_duration_seconds_bucket{_labels(kind=kind, name=name, le=str(bound / 1000))} {acc}"
            )
        lines.append(f"leaddesk_duration_seconds_bucket{_labels(kind=kind, name=name, le='+Inf')} {s.count}")
        lines.append(f"leaddesk_duration_seconds_sum{_labels(kind=kind, name=name)} {s.total / 1000:.6f}")
        lines.append(f"leaddesk_duration_seconds_count{_labels(kind=kind, name=name)} {s.count}")
    lines += ["# HELP leaddesk_failures_total Requests answered 5xx, failed worker steps and model calls.",
              "# TYPE leaddesk_failures_total counter"]  # fmt: skip
    for (kind, name), s in sorted(RECORDER.lifetime().items()):
        if kind != "vital":
            lines.append(f"leaddesk_failures_total{_labels(kind=kind, name=name)} {s.errors}")
    open_errors = db.scalar(select(func.count()).select_from(ErrorGroup).where(ErrorGroup.status == "open"))
    pending = db.scalar(
        select(func.count())
        .select_from(InboundEvent)
        .where(InboundEvent.status.in_([EventStatus.PENDING, EventStatus.RETRY, EventStatus.PROCESSING]))
    )
    lines += [
        "# HELP leaddesk_open_errors Kinds of error not yet resolved or ignored.",
        "# TYPE leaddesk_open_errors gauge",
        f"leaddesk_open_errors {open_errors or 0}",
        "# HELP leaddesk_queue_pending Webhook events waiting to be handled.",
        "# TYPE leaddesk_queue_pending gauge",
        f"leaddesk_queue_pending {pending or 0}",
        "# HELP leaddesk_up 1 while the server answers.",
        "# TYPE leaddesk_up gauge",
        "leaddesk_up 1",
    ]
    return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
