"""Periodic jobs that keep the installation healthy (Week 11, D-059 - D-061).

The background worker calls `OpsJobs.run_due()` after each round. Each job has an
interval; it runs in the worker's thread and never raises (a failing job is
logged, and alerts the admins when that is the point of it).

  offsite      hourly   copy the newest daily backup off the machine (encrypted)
  errors       1 min    alert the admins when errors pile up
  uptime       5 min    tell the uptime monitor we are alive (HEALTHCHECK_PING_URL)
  retention    daily    erase customers inactive too long; delete old raw webhooks
  audit_check  daily    check the audit chain; alert at once if it was changed
  fingerprint  weekly   email the admins the audit log's fingerprint (keep the emails)
  monitoring   15 s     write tracked errors and timings; alert on new kinds of error (Week 14)
  perf_alerts  1 min    alert when the API is slow or events wait in the queue (Week 14)
  monitor_prune hourly  roll minute timings into hours; forget old errors (Week 14)
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.backup import BackupError
from app.config import get_settings
from app.db.base import utcnow
from app.db.models import Business
from app.db.session import session_scope
from app.ops import offsite, perf, retention, status, tracking
from app.ops.alerts import system_alert
from app.ops.crypto import BackupCryptoError
from app.ops.errors import RECENT_ERRORS, WINDOW_SECONDS
from app.ops.health import SystemHealth, WorkerLike

log = logging.getLogger(__name__)


@dataclass
class Job:
    name: str
    every_seconds: Callable[[], float]
    run: Callable[[], Any]
    last: float = float("-inf")

    def due(self, now: float) -> bool:
        return now - self.last >= self.every_seconds()


class OpsJobs:
    def __init__(
        self, worker: WorkerLike | None = None, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._worker = worker
        self._transport = transport
        s = get_settings
        self.jobs = [
            Job("offsite", lambda: 3600, self.offsite_backup),
            Job("errors", lambda: 60, self.error_alerts),
            Job("uptime", lambda: s().healthcheck_ping_minutes * 60, self.uptime_ping),
            Job("retention", lambda: 6 * 3600, self.retention),  # checks 4x a day, works once a day
            Job("audit_check", lambda: 6 * 3600, self.audit_check),
            Job("fingerprint", lambda: 6 * 3600, self.weekly_fingerprint),
            Job("accounts_prune", lambda: 3600, self.accounts_prune),  # Week 13
            Job("monitoring", lambda: 15, self.monitoring),  # Week 14 (D-079, D-080)
            Job("perf_alerts", lambda: 60, self.perf_alerts),
            Job("monitor_prune", lambda: 3600, self.monitor_prune),
        ]

    def run_due(self) -> list[str]:
        now = time.monotonic()
        ran = []
        for job in self.jobs:
            if not job.due(now):
                continue
            job.last = now
            try:
                with perf.timed("job", f"ops {job.name}"):
                    job.run()
                ran.append(job.name)
            except Exception:  # noqa: BLE001 - one job must not stop the others
                log.exception("ops job failed", extra={"job": job.name})
        return ran

    # ------------------------------------------------------------------ jobs

    def monitoring(self) -> None:
        with session_scope() as s:
            record_monitoring(s)

    def monitor_prune(self) -> None:
        from app.services import sessions

        with session_scope() as s:
            perf.rollup(s)
            tracking.prune(s)
            sessions.prune(s)

    def perf_alerts(self) -> None:
        """Slow answers (p95 over 10 minutes) or a backed-up event queue: tell the admins."""
        from app.db.enums import EventStatus
        from app.db.models import InboundEvent

        settings = get_settings()
        now = utcnow()
        with session_scope() as s:
            record_monitoring(s)
            recent = perf.overall(s, "http", now - timedelta(minutes=10))
            p95 = recent.percentile(95)
            if recent.count >= settings.perf_alert_min_requests and p95 and p95 > settings.perf_slow_ms:
                slow = sorted(
                    perf.by_name(s, "http", now - timedelta(minutes=10)).items(),
                    key=lambda kv: -(kv[1].percentile(95) or 0),
                )[:3]
                lines = "\n".join(
                    f"- {name}: p95 {st.percentile(95):.0f} ms ({st.count} requests)" for name, st in slow
                )
                system_alert(
                    s,
                    "slow",
                    "The dashboard is slow",
                    f"95% of requests in the last 10 minutes took up to {p95:.0f} ms "
                    f"(the limit is {settings.perf_slow_ms:.0f} ms). The slowest:\n{lines}\n\n"
                    "Settings -> Performance shows when it started. A busy AI model or a full disk "
                    "are the usual causes.",
                    every=timedelta(hours=1),
                )
            oldest = s.scalar(
                select(func.min(InboundEvent.received_at)).where(
                    InboundEvent.status.in_([EventStatus.PENDING, EventStatus.RETRY])
                )
            )
            if oldest is not None and now - oldest > timedelta(minutes=settings.queue_alert_minutes):
                waiting = int((now - oldest).total_seconds() // 60)
                system_alert(
                    s,
                    "queue",
                    "Customers' messages are waiting",
                    f"The oldest message from Meta has waited {waiting} minutes to be handled. "
                    "Customers may not be getting answers. Settings -> System shows whether the "
                    "background worker and the AI model are working.",
                    every=timedelta(hours=1),
                )

    def accounts_prune(self) -> None:
        """Old test-mailbox emails, sent emails after 30 days, spent codes and rate-limit rows."""
        from app.mail import outbox
        from app.services import accounts

        with session_scope() as s:
            outbox.prune(s)
            accounts.prune(s)

    def offsite_backup(self) -> None:
        if not offsite.configured():
            return
        with session_scope() as s:
            previous = status.read(s, offsite.STATUS_KEY)
            try:
                offsite.run(s)
                return
            except (offsite.OffsiteError, BackupError, BackupCryptoError, OSError) as exc:
                error = str(exc)[:300]
            last_ok = previous.get("at") if previous.get("ok") else previous.get("last_ok_at")
            status.write(s, offsite.STATUS_KEY, ok=False, error=error, last_ok_at=last_ok)
            log.error("off-site backup failed", extra={"error": error})
            system_alert(
                s,
                "offsite_backup",
                "Off-site backup failed",
                f"The encrypted copy of today's backup could not be stored off this machine: {error}\n\n"
                "It is retried every hour. Until it works, the only backups are on this machine. "
                "Settings -> System shows the current state.",
            )

    def error_alerts(self) -> None:
        settings = get_settings()
        n = RECENT_ERRORS.count_recent()
        if n < settings.error_alert_threshold:
            return
        latest = RECENT_ERRORS.latest(3)
        lines = "\n".join(f"- {e.at:%H:%M} UTC {e.logger}: {e.message[:200]}" for e in latest)
        with session_scope() as s:
            system_alert(
                s,
                "errors",
                f"{n} errors in the last {WINDOW_SECONDS // 60} minutes",
                f"The server logged {n} errors in the last {WINDOW_SECONDS // 60} minutes. "
                f"The newest:\n{lines}\n\n"
                "Settings -> System lists them; the server log has the details (search for the trace ID).",
                every=timedelta(hours=1),
            )

    def uptime_ping(self) -> None:
        url = get_settings().healthcheck_ping_url
        if not url:
            return
        with session_scope() as s:
            report = SystemHealth(s, self._worker).report(full=False)
            if report.status == "down":
                return  # say nothing: the monitor alerts when the pings stop
            try:
                with httpx.Client(timeout=10, transport=self._transport) as client:
                    client.get(url).raise_for_status()
                status.write(s, "uptime_ping", ok=True)
            except httpx.HTTPError as exc:
                status.write(s, "uptime_ping", ok=False, error=str(exc)[:200])
                log.warning("uptime monitor not reachable", extra={"error": str(exc)[:200]})

    def retention(self) -> None:
        with session_scope() as s:
            last = status.when(status.read(s, "retention"))
        if last is not None and utcnow() - last < timedelta(hours=23):
            return
        totals = retention.run()
        with session_scope() as s:
            status.write(s, "retention", **totals)

    def audit_check(self) -> None:
        from app.services.audit_chain import AuditChain

        with session_scope() as s:
            for bid in s.scalars(select(Business.business_id)):
                report = AuditChain(s, bid).verify()
                if report.intact:
                    continue
                log.error("audit log chain broken", extra={"business_id": bid, "problem": report.problem})
                system_alert(
                    s,
                    "audit_chain",
                    "The audit log was changed outside the dashboard",
                    f"{report.problem}\n\nSomeone with access to the server or the database file changed "
                    "the audit log. Open the Audit log page, compare with a backup, and check who has "
                    "access to the server.",
                    business_id=bid,
                )

    def weekly_fingerprint(self) -> None:
        from app.services.audit_chain import AuditChain

        with session_scope() as s:
            last = status.when(status.read(s, "fingerprint_sent"))
            if last is not None and utcnow() - last < timedelta(days=7):
                return
            sent = 0
            for bid in s.scalars(select(Business.business_id).where(Business.is_active.is_(True))):
                report = AuditChain(s, bid).verify()
                if not report.head_seq:
                    continue
                system_alert(
                    s,
                    "fingerprint",
                    f"Weekly audit log fingerprint (entry #{report.head_seq})",
                    f"Audit log entry #{report.head_seq} has the fingerprint\n{report.head_hash}\n\n"
                    "Keep this email. If the log is ever rewritten, this entry's fingerprint will no longer "
                    "match: Audit log -> Export CSV shows each entry's hash.",
                    every=timedelta(days=6),
                    business_id=bid,
                )
                sent += 1
            status.write(s, "fingerprint_sent", businesses=sent)


def record_monitoring(session: Session) -> None:
    """Write waiting errors and timings; alert the admins about new kinds of error (D-079)."""
    perf.flush(session)
    for group, why in tracking.TRACKER.flush(session):
        if group.status == "ignored":
            continue
        title, body = tracking.alert_text(group, why)
        system_alert(session, f"error:{group.fingerprint[:24]}", title, body)
