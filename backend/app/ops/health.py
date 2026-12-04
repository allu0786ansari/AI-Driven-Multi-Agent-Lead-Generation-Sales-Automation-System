"""How the installation is doing, in plain words (Week 11, D-059).

One `Check` per part (database, background worker, waiting work, failures,
backups, disk, errors, uptime monitor). `/api/health` returns the summary for
uptime monitors and Docker; the System page (Settings -> System) shows each check.

Status: ok | warn | bad | off. The server is "down" (HTTP 503 from /api/health)
only when it cannot do its job: no database, or a worker that has stopped looping.
"""

from __future__ import annotations

import shutil
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import __version__
from app.backup import BackupError, database_path, list_backups
from app.config import Settings, get_settings
from app.db.base import utcnow
from app.db.enums import DeliveryStatus, EventStatus, NotificationStatus
from app.db.models import InboundEvent, Message, Notification
from app.ops import config_check, offsite, status
from app.ops.errors import RECENT_ERRORS, WINDOW_SECONDS

Level = Literal["ok", "warn", "bad", "off"]
STARTED = time.time()


class WorkerLike(Protocol):
    @property
    def seconds_since_loop(self) -> float | None: ...


@dataclass
class Check:
    key: str
    label: str
    status: Level
    detail: str


@dataclass
class HealthReport:
    status: Literal["ok", "degraded", "down"]
    version: str
    env: str
    started_at: str
    checks: list[Check] = field(default_factory=list)
    setup: list[dict[str, str]] = field(default_factory=list)  # config_check findings
    errors: list[dict[str, str]] = field(default_factory=list)  # recent errors (masked)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def check(self, key: str) -> Check | None:
        return next((c for c in self.checks if c.key == key), None)


def _ago(then: datetime | None, now: datetime) -> str:
    if then is None:
        return "never"
    minutes = int((now - then).total_seconds() // 60)
    if minutes < 2:
        return "just now"
    if minutes < 120:
        return f"{minutes} minutes ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} hours ago"
    return f"{minutes // 1440} days ago"


class SystemHealth:
    def __init__(self, session: Session, worker: WorkerLike | None, settings: Settings | None = None) -> None:
        self._s = session
        self._worker = worker
        self._cfg = settings or get_settings()
        self._now = utcnow()

    # ---------------------------------------------------------------- checks

    def database(self) -> Check:
        try:
            self._s.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001
            return Check("database", "Database", "bad", f"Not reachable: {str(exc)[:120]}")
        return Check("database", "Database", "ok", "Working")

    def worker(self) -> Check:
        label = "Background work"
        if self._worker is None:
            return Check("worker", label, "off", "Not running in this process (WORKER_ENABLED=false)")
        since = self._worker.seconds_since_loop
        if since is None:
            return Check("worker", label, "warn", "Starting")
        if since > self._cfg.worker_stale_seconds:
            return Check(
                "worker", label, "bad", f"Stuck: last round {int(since)} seconds ago. Restart the server."
            )
        return Check("worker", label, "ok", f"Running (last round {int(since)} s ago)")

    def waiting(self) -> Check:
        waiting = select(func.count(), func.min(InboundEvent.received_at)).where(
            InboundEvent.status.in_((EventStatus.PENDING, EventStatus.RETRY, EventStatus.PROCESSING))
        )
        n, oldest = self._s.execute(waiting).one()
        queued_msgs = self._s.scalar(
            select(func.count())
            .select_from(Message)
            .where(
                Message.delivery_status.in_((DeliveryStatus.QUEUED, DeliveryStatus.SENDING)),
                Message.timestamp < self._now - timedelta(minutes=5),
            )
        )
        label = "Waiting work"
        age = (self._now - oldest).total_seconds() / 60 if oldest else 0
        if (n and age > 15) or queued_msgs:
            parts = []
            if n:
                parts.append(f"{n} incoming events, oldest {int(age)} min")
            if queued_msgs:
                parts.append(f"{queued_msgs} messages waiting over 5 min to be sent")
            return Check("waiting", label, "warn", "; ".join(parts))
        return Check("waiting", label, "ok", f"{n} incoming events waiting" if n else "Nothing waiting")

    def failures(self) -> Check:
        day = self._now - timedelta(hours=24)
        events = self._s.scalar(
            select(func.count())
            .select_from(InboundEvent)
            .where(InboundEvent.status == EventStatus.FAILED, InboundEvent.received_at >= day)
        )
        messages = self._s.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.delivery_status == DeliveryStatus.FAILED, Message.timestamp >= day)
        )
        alerts = self._s.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.status == NotificationStatus.FAILED, Notification.created_at >= day)
        )
        label = "Failures (24 hours)"
        if not (events or messages or alerts):
            return Check("failures", label, "ok", "None")
        detail = (
            f"{events} incoming events not handled, {messages} messages not delivered, "
            f"{alerts} alerts not sent. See Activity and Alerts."
        )
        return Check("failures", label, "warn", detail)

    def backup(self) -> Check:
        label = "Daily backup"
        if self._cfg.backup_keep <= 0:
            return Check("backup", label, "bad", "Switched off (BACKUP_KEEP=0)")
        try:
            database_path()
            latest = next(iter(list_backups()), None)
        except (BackupError, OSError) as exc:
            return Check("backup", label, "off", str(exc))
        if latest is None:
            return Check("backup", label, "warn", "None yet (made within an hour of starting)")
        age = self._now - latest.created_at
        level: Level = "ok" if age < timedelta(hours=26) else "bad"
        return Check(
            "backup", label, level, f"{_ago(latest.created_at, self._now)}, {latest.size // 1024} KB"
        )

    def offsite(self) -> Check:
        label = "Off-site copy"
        if not offsite.configured(self._cfg):
            level: Level = "warn" if self._cfg.app_env == "production" else "off"
            return Check("offsite", label, level, "Not set up: backups stay on this machine (OFFSITE_BACKUP)")
        last = status.read(self._s, offsite.STATUS_KEY)
        when = status.when(last)
        if not last:
            return Check("offsite", label, "warn", "Not copied yet (after the first daily backup)")
        if not last.get("ok"):
            ok_at = status.when(last, "last_ok_at")
            return Check(
                "offsite", label, "bad",
                f"Failing: {last.get('error', 'unknown error')}. Last good copy {_ago(ok_at, self._now)}.",
            )  # fmt: skip
        level = "ok" if when and self._now - when < timedelta(hours=50) else "warn"
        return Check("offsite", label, level, f"{_ago(when, self._now)} to {last.get('target', '')}")

    def disk(self) -> Check:
        label = "Disk space"
        try:
            folder = database_path().parent
        except BackupError:
            folder = Path(self._cfg.backup_dir)
        try:
            free = shutil.disk_usage(folder if folder.exists() else Path.cwd()).free
        except OSError as exc:
            return Check("disk", label, "off", str(exc))
        gb = free / 1024**3
        level: Level = "ok" if gb >= 2 else "warn" if gb >= 0.5 else "bad"
        return Check("disk", label, level, f"{gb:.1f} GB free")

    def errors(self) -> Check:
        n = RECENT_ERRORS.count_recent()
        minutes = WINDOW_SECONDS // 60
        if n == 0:
            return Check("errors", "Errors", "ok", f"None in the last {minutes} minutes")
        level: Level = "bad" if n >= self._cfg.error_alert_threshold else "warn"
        return Check("errors", "Errors", level, f"{n} in the last {minutes} minutes (newest below)")

    def uptime(self) -> Check:
        label = "Uptime monitor"
        if not self._cfg.healthcheck_ping_url:
            return Check(
                "uptime", label, "warn" if self._cfg.app_env == "production" else "off", "Not set up"
            )
        last = status.read(self._s, "uptime_ping")
        if not last:
            return Check("uptime", label, "warn", "Not called yet")
        if not last.get("ok"):
            return Check("uptime", label, "warn", f"Last call failed: {last.get('error')}")
        return Check("uptime", label, "ok", f"Told it we are up {_ago(status.when(last), self._now)}")

    # ---------------------------------------------------------------- report

    def report(self, full: bool = True) -> HealthReport:
        checks = [self.database()]
        if checks[0].status == "ok":
            checks += [self.worker(), self.waiting(), self.failures(), self.backup(), self.offsite()]
            if full:
                checks += [self.uptime()]
        checks += [self.disk(), self.errors()]
        down = any(c.status == "bad" and c.key in ("database", "worker") for c in checks)
        degraded = any(c.status == "bad" for c in checks)
        report = HealthReport(
            status="down" if down else "degraded" if degraded else "ok",
            version=__version__,
            env=self._cfg.app_env,
            started_at=datetime.fromtimestamp(STARTED).astimezone().isoformat(),
            checks=checks,
        )
        if full:
            report.setup = [asdict(f) for f in config_check.findings(self._cfg)]
            report.errors = [
                {"at": e.at.isoformat(), "where": e.logger, "message": e.message, "trace_id": e.trace_id}
                for e in RECENT_ERRORS.latest(20)
            ]
        return report
