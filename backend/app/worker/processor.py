"""Background processing of stored webhook events.

The `inbound_events` table is the work queue: no Redis needed, which keeps the
prototype simple to run on Windows. Events are claimed, dispatched through the
router, and marked processed / ignored. A failing handler is retried with
exponential backoff up to `worker_max_attempts`, then marked failed.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta

from sqlalchemy import or_, select, update

from app.alerts.notify import deliver_notifications
from app.backup import backup_if_due
from app.config import get_settings
from app.db.base import utcnow
from app.db.checkpoint import checkpoints_allowed
from app.db.enums import EventStatus
from app.db.models import InboundEvent
from app.db.session import session_scope
from app.logging_config import trace_id_var
from app.messaging.outbox import deliver_pending
from app.meta_feedback import deliver_meta_events
from app.nurture.agent import run_nurture
from app.router.dispatcher import dispatch
from app.services.audit_chain import seal_all
from app.services.sign_in_guard import SignInGuard
from app.sheets.mirror import get_writer, sync_all

log = logging.getLogger(__name__)

# An event stuck in "processing" this long (e.g. server killed mid-run) is picked up again.
STALE_PROCESSING_AFTER = timedelta(minutes=5)


def _due_condition(now):  # noqa: ANN001, ANN202
    """Pending/retry events whose time has come, or processing events that went stale."""
    return or_(
        InboundEvent.status.in_([EventStatus.PENDING, EventStatus.RETRY])
        & (InboundEvent.next_attempt_at <= now),
        (InboundEvent.status == EventStatus.PROCESSING)
        & (InboundEvent.next_attempt_at <= now - STALE_PROCESSING_AFTER),
    )


def _claim_batch(limit: int) -> list[str]:
    """Atomically move due events to PROCESSING and return their ids."""
    now = utcnow()
    with session_scope() as s:
        candidates = s.scalars(
            select(InboundEvent.id).where(_due_condition(now)).order_by(InboundEvent.received_at).limit(limit)
        ).all()
        claimed: list[str] = []
        for event_id in candidates:
            # Conditional update = claim; if another worker got it first, rowcount is 0.
            # next_attempt_at records when processing started (used for stale detection).
            res = s.execute(
                update(InboundEvent)
                .where(InboundEvent.id == event_id, _due_condition(now))
                .values(
                    status=EventStatus.PROCESSING, next_attempt_at=now, attempts=InboundEvent.attempts + 1
                )
            )
            if res.rowcount:
                claimed.append(event_id)
        return claimed


def _process_one(event_id: str) -> str:
    settings = get_settings()
    with session_scope() as s:
        event = s.get(InboundEvent, event_id)
        if event is None:
            return "missing"
        token = trace_id_var.set(event.trace_id)
        # The attempt was counted when the event was claimed, so this transaction writes nothing
        # until the handler does; a handler may commit its work so far before calling the model
        # (checkpoint, D-055). A failure rolls back what came after the last checkpoint.
        try:
            with checkpoints_allowed():
                result = dispatch(s, event)
            event.status = result.status
            event.result_note = result.note
            event.error = None
            event.processed_at = utcnow()
            log.info("event handled", extra={"event_type": event.event_type, "status": event.status})
        except Exception as exc:  # noqa: BLE001 - any handler failure is retried
            s.rollback()
            event = s.get(InboundEvent, event_id)
            if event.attempts >= settings.worker_max_attempts:
                event.status = EventStatus.FAILED
                event.processed_at = utcnow()
            else:
                event.status = EventStatus.RETRY
                delay = settings.worker_backoff_base_seconds * (2 ** (event.attempts - 1))
                event.next_attempt_at = utcnow() + timedelta(seconds=delay)
            event.error = f"{type(exc).__name__}: {exc}"[:2000]
            log.exception(
                "event handler failed",
                extra={"event_type": event.event_type, "attempt": event.attempts, "status": event.status},
            )
        finally:
            trace_id_var.reset(token)
        return event.status


def process_pending(limit: int = 50) -> dict[str, int]:
    """Process all currently due events once. Returns a count per resulting status."""
    counts: dict[str, int] = {}
    for event_id in _claim_batch(limit):
        status = _process_one(event_id)
        counts[status] = counts.get(status, 0) + 1
    return counts


def run_once() -> dict[str, int]:
    """One worker cycle: handle due events, send the messages they queued, then the alerts."""
    counts = process_pending()
    sent = deliver_pending()
    alerts = deliver_notifications()
    feedback = deliver_meta_events()
    return {
        **{f"meta_{k}": v for k, v in feedback.items() if k != "skipped"},
        **{f"event_{k}": v for k, v in counts.items()},
        **{f"message_{k}": v for k, v in sent.items()},
        **{f"alert_{k}": v for k, v in alerts.items() if k != "skipped"},
    }


class Worker:
    """Runs `run_once` (events, then outbox) in a loop inside the FastAPI process.

    `wake()` is called by the webhook endpoint so new events are handled within
    milliseconds instead of waiting for the next poll.
    """

    def __init__(self, poll_seconds: float) -> None:
        self.poll_seconds = poll_seconds
        self._wake = asyncio.Event()
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._sheets_writer = None
        self._sheets_disabled = False
        self._last_sheets_sync = 0.0
        self._last_nurture = float("-inf")
        self._last_backup_check = float("-inf")

    def _sync_sheets_if_due(self) -> None:
        """Runs in a worker thread. Rewrites the lead mirror at most every SHEETS_SYNC_SECONDS."""
        settings = get_settings()
        if settings.sheets_mode == "off" or self._sheets_disabled:
            return
        if time.monotonic() - self._last_sheets_sync < settings.sheets_sync_seconds:
            return
        self._last_sheets_sync = time.monotonic()
        if self._sheets_writer is None:
            try:
                self._sheets_writer = get_writer()
            except (ValueError, OSError) as exc:
                self._sheets_disabled = True
                log.error("sheets mirror disabled: %s", exc)
                return
        sync_all(self._sheets_writer)

    def _nurture_if_due(self) -> bool:
        """Runs in a worker thread. Queues due follow-ups every NURTURE_CHECK_MINUTES."""
        if time.monotonic() - self._last_nurture < get_settings().nurture_check_minutes * 60:
            return False
        self._last_nurture = time.monotonic()
        return bool(run_nurture().get("sent"))

    def _backup_if_due(self) -> None:
        """Runs in a worker thread. Checks hourly; makes the day's backup if there is none yet."""
        if time.monotonic() - self._last_backup_check < 3600:
            return
        self._last_backup_check = time.monotonic()
        backup_if_due()
        with session_scope() as s:  # sign-in attempts are kept 30 days (Week 9, D-052)
            SignInGuard(s).prune()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="event-worker")

    async def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._task is not None:
            await self._task

    def wake(self) -> None:
        self._wake.set()

    async def _run(self) -> None:
        log.info("worker started")
        while not self._stop.is_set():
            # Clear before working: a wake() that arrives mid-batch is not lost.
            self._wake.clear()
            try:
                while True:
                    counts = await asyncio.to_thread(run_once)
                    if not counts:
                        break
                if await asyncio.to_thread(self._nurture_if_due):
                    await asyncio.to_thread(run_once)  # send the follow-ups just queued
                await asyncio.to_thread(self._sync_sheets_if_due)
                await asyncio.to_thread(seal_all)  # number and hash new audit entries (D-054)
                await asyncio.to_thread(self._backup_if_due)
            except Exception:  # noqa: BLE001 - keep the worker alive
                log.exception("worker loop error")
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.poll_seconds)
            except TimeoutError:
                pass
        log.info("worker stopped")
