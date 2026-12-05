"""Centralized error tracking (Week 14, D-079).

Errors from three places land in one list, grouped by kind:

  server   an unexpected error answering a request (the person saw "Something went wrong")
           or any error the server logged
  worker   a webhook event, delivery or ops job that failed in the background
  browser  a crash or unhandled error in someone's dashboard (POST /api/client-errors)

Each occurrence gets a fingerprint - source + error type + where it happened (the innermost
frame of our own code, without line numbers, so an unrelated edit doesn't split a group; or
the message with numbers and IDs taken out). Same fingerprint, same group: counted, with
first and last seen, the people affected and the version. The newest 50 occurrences of each
are kept with their stack trace (personal data masked) and trace ID.

A new kind of error, or one marked resolved that comes back, alerts the admins (once a day
per kind). Admins mark groups resolved or ignored on Settings -> Errors.

Capturing never touches the database: occurrences wait in memory (at most 500) and the
worker writes them every 15 seconds (`flush`), so an error about the database itself is
still captured once it is back.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import traceback
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from types import TracebackType
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import __version__
from app.db.base import utcnow
from app.db.models import ErrorEvent, ErrorGroup
from app.logging_config import mask_pii, trace_id_var

log = logging.getLogger(__name__)

KEEP_EVENTS = 50  # per group
KEEP_EVENT_DAYS = 30
KEEP_CLOSED_GROUP_DAYS = 90  # resolved / ignored groups not seen again are forgotten
MAX_PENDING = 500
MAX_USERS = 100
SOURCES = ("server", "worker", "browser")
STATUSES = ("open", "resolved", "ignored")

_APP_DIR = str(Path(__file__).resolve().parents[1])  # .../backend/app

# Browser noise that is not ours to fix (extensions, benign browser warnings).
_BROWSER_NOISE = re.compile(
    r"ResizeObserver loop|^Script error\.?$|chrome-extension://|moz-extension://|safari-extension://"
)


@dataclass
class Occurrence:
    source: str
    kind: str
    message: str
    location: str
    where: str = ""
    trace_id: str = ""
    user_id: str | None = None
    device: str = ""
    detail: str = ""
    at: datetime = field(default_factory=utcnow)
    release: str = __version__

    @property
    def fingerprint(self) -> str:
        basis = self.location or normalize_message(self.message)
        return hashlib.sha256(f"{self.source}|{self.kind}|{basis}".encode()).hexdigest()[:40]


def normalize_message(message: str) -> str:
    """'Lead 3f2a... not found after 12 tries' -> 'Lead <id> not found after <n> tries'."""
    m = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<id>", message, flags=re.I)
    m = re.sub(r"\b[0-9a-f]{16,}\b", "<id>", m, flags=re.I)
    m = re.sub(r"'[^']{0,200}'|\"[^\"]{0,200}\"", "'…'", m)
    m = re.sub(r"\d+(\.\d+)?", "<n>", m)
    return m[:300]


def _our_frame(tb: TracebackType | None) -> str:
    """'app/services/team.py in update' - the innermost frame in our code (no line number)."""
    best = ""
    for frame, _ in traceback.walk_tb(tb):
        path = frame.f_code.co_filename
        if path.startswith(_APP_DIR) and "/app/ops/tracking.py" not in path.replace("\\", "/"):
            rel = "app/" + Path(path).resolve().relative_to(_APP_DIR).as_posix()
            best = f"{rel} in {frame.f_code.co_name}"
    return best


MAX_DETAIL = 8000


def _clip(text: str, limit: int = MAX_DETAIL) -> str:
    """Long stacks keep their start (what was called) and their end (what failed)."""
    if len(text) <= limit:
        return text
    head = limit // 4
    return f"{text[:head]}\n  ... ({len(text) - limit} characters left out) ...\n{text[-(limit - head) :]}"


def _stack(exc: BaseException) -> str:
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return _clip(mask_pii(text))


class Tracker:
    def __init__(self) -> None:
        self._pending: deque[Occurrence] = deque(maxlen=MAX_PENDING)
        self._lock = threading.Lock()

    # --------------------------------------------------------------- capture

    def add(self, occ: Occurrence) -> None:
        with self._lock:
            self._pending.append(occ)

    def capture_exception(
        self,
        exc: BaseException,
        *,
        source: str = "server",
        where: str = "",
        user_id: str | None = None,
        trace_id: str | None = None,
    ) -> None:
        try:
            self.add(
                Occurrence(
                    source=source,
                    kind=type(exc).__qualname__[:120],
                    message=mask_pii(str(exc) or type(exc).__name__)[:500],
                    location=_our_frame(exc.__traceback__),
                    where=where[:300],
                    trace_id=(trace_id or trace_id_var.get() or "")[:32],
                    user_id=user_id,
                    detail=_stack(exc),
                )
            )
        except Exception:  # noqa: BLE001 - tracking must never break the request
            pass

    def capture_browser(
        self,
        *,
        kind: str,
        message: str,
        stack: str = "",
        page: str = "",
        device: str = "",
        user_id: str | None = None,
        component_stack: str = "",
    ) -> bool:
        """False when the report is browser noise (extensions etc.) and was dropped."""
        if _BROWSER_NOISE.search(message) or _BROWSER_NOISE.search(stack[:500]):
            return False
        first = next((ln.strip() for ln in stack.splitlines() if "/assets/" in ln or ".js" in ln), "")
        location = re.sub(r"-[A-Za-z0-9_-]{8}\.js", ".js", first)  # Vite's content hash
        location = re.sub(r":\d+:\d+\)?$", "", re.sub(r"https?://[^/]+", "", location))[:300]
        detail = mask_pii(
            "\n".join(x for x in (stack, component_stack and "Components:" + component_stack) if x)
        )
        self.add(
            Occurrence(
                source="browser",
                kind=(kind or "Error")[:120],
                message=mask_pii(message)[:500],
                location=location,
                where=page[:300],
                user_id=user_id,
                device=device[:120],
                detail=_clip(detail),
            )
        )
        return True

    def pending(self) -> int:
        with self._lock:
            return len(self._pending)

    def clear(self) -> None:
        with self._lock:
            self._pending.clear()

    # ----------------------------------------------------------------- store

    def flush(self, session: Session) -> list[tuple[ErrorGroup, str]]:
        """Write waiting occurrences. Returns the groups that are new or came back, for alerts."""
        with self._lock:
            items = list(self._pending)
            self._pending.clear()
        news: list[tuple[ErrorGroup, str]] = []
        for occ in items:
            fp = occ.fingerprint
            group = session.scalar(select(ErrorGroup).where(ErrorGroup.fingerprint == fp))
            if group is None:
                group = ErrorGroup(
                    fingerprint=fp, source=occ.source, kind=occ.kind, message=occ.message,
                    location=occ.location, status="open", count=0, users=[],
                    first_seen_at=occ.at, last_seen_at=occ.at,
                    first_release=occ.release, last_release=occ.release,
                )  # fmt: skip
                session.add(group)
                session.flush()
                news.append((group, "new"))
            elif group.status == "resolved":
                group.status = "open"
                group.regressed_at = occ.at
                news.append((group, "regressed"))
            group.count += 1
            group.last_seen_at = max(group.last_seen_at, occ.at)
            group.last_release = occ.release
            group.message = occ.message  # the newest wording
            if occ.user_id and occ.user_id not in (group.users or []) and len(group.users or []) < MAX_USERS:
                group.users = [*(group.users or []), occ.user_id]
            session.add(
                ErrorEvent(
                    group_id=group.group_id, at=occ.at, trace_id=occ.trace_id, user_id=occ.user_id,
                    release=occ.release, where=occ.where, device=occ.device, detail=occ.detail,
                )
            )  # fmt: skip
        session.flush()
        for gid in {g.group_id for g, _ in news} | {
            g.group_id for g in session.scalars(select(ErrorGroup).where(ErrorGroup.count > KEEP_EVENTS))
        }:
            _trim(session, gid)
        return news


def _trim(session: Session, group_id: str) -> None:
    keep = session.scalars(
        select(ErrorEvent.event_id)
        .where(ErrorEvent.group_id == group_id)
        .order_by(ErrorEvent.at.desc())
        .limit(KEEP_EVENTS)
    ).all()
    if keep:
        session.execute(
            delete(ErrorEvent).where(ErrorEvent.group_id == group_id, ErrorEvent.event_id.not_in(keep))
        )


def prune(session: Session, now: datetime | None = None) -> None:
    now = now or utcnow()
    session.execute(delete(ErrorEvent).where(ErrorEvent.at < now - timedelta(days=KEEP_EVENT_DAYS)))
    old = session.scalars(
        select(ErrorGroup.group_id).where(
            ErrorGroup.status != "open",
            ErrorGroup.last_seen_at < now - timedelta(days=KEEP_CLOSED_GROUP_DAYS),
        )
    ).all()
    if old:
        session.execute(delete(ErrorEvent).where(ErrorEvent.group_id.in_(old)))
        session.execute(delete(ErrorGroup).where(ErrorGroup.group_id.in_(old)))


TRACKER = Tracker()


class TrackingHandler(logging.Handler):
    """Every ERROR the server logs becomes a tracked error (unless already captured)."""

    def __init__(self, tracker: Tracker = TRACKER) -> None:
        super().__init__(level=logging.ERROR)
        self._tracker = tracker

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if getattr(record, "tracked", False) or record.name.startswith("app.ops.tracking"):
                return
            source = (
                "worker" if record.name.startswith(("app.worker", "app.ops.jobs", "app.outbox")) else "server"
            )
            if record.exc_info and record.exc_info[1] is not None:
                exc = record.exc_info[1]
                self._tracker.capture_exception(exc, source=source, where=record.getMessage()[:300])
                return
            message = mask_pii(record.getMessage())
            self._tracker.add(
                Occurrence(
                    source=source,
                    kind=f"Logged error ({record.name})"[:120],
                    message=message[:500],
                    location="",
                    where=f"{record.pathname.rsplit('/app/', 1)[-1]} in {record.funcName}"[:300],
                    trace_id=trace_id_var.get() or "",
                    detail=message[:8000],
                )
            )
        except Exception:  # noqa: BLE001 - a logging handler must never raise
            self.handleError(record)


def alert_text(group: ErrorGroup, why: str) -> tuple[str, str]:
    where = {"server": "on the server", "worker": "in the background work", "browser": "in people's browsers"}
    title = ("Error came back: " if why == "regressed" else "New error: ") + f"{group.kind}"[:80]
    what = "An error marked resolved happened again" if why == "regressed" else "A new kind of error happened"
    body = (
        f"{what} {where.get(group.source, '')}:\n\n{group.message[:300]}\n"
        + (f"\nWhere: {group.location}\n" if group.location else "")
        + "\nSettings -> Errors shows how often, who it affected and the details."
    )
    return title, body


def summary(group: ErrorGroup) -> dict[str, Any]:
    return {
        "group_id": group.group_id,
        "source": group.source,
        "kind": group.kind,
        "message": group.message,
        "location": group.location,
        "status": group.status,
        "count": group.count,
        "users_affected": len(group.users or []),
        "first_seen_at": group.first_seen_at,
        "last_seen_at": group.last_seen_at,
        "first_release": group.first_release,
        "last_release": group.last_release,
        "resolved_at": group.resolved_at,
        "resolved_by": group.resolved_by,
        "regressed_at": group.regressed_at,
    }
