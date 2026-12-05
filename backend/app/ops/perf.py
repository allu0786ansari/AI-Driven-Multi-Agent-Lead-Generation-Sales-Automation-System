"""Performance monitoring (Week 14, D-080).

What is timed, in this process:

  http   every API and webhook request, by route ("GET /api/leads/{lead_id}"); 5xx = error
  job    the background worker: each event handled ("event whatsapp.message"), how long
         events waited in the queue ("queue wait"), each delivery round
  model  each call to the AI model ("ollama:qwen2.5:7b"); a failed call = error
  vital  page-load measures sent by people's browsers (LCP, INP, CLS, FCP, TTFB), by page

Measurements are added up in memory per minute (`RECORDER.observe`) and written to
`perf_buckets` by the worker every 15 seconds (`flush`). Minute rows are kept two days,
then rolled up into hours, kept 30 days (`rollup`). Percentiles come from fixed histogram
buckets, so they are exact to the bucket (e.g. "p95 <= 250 ms").

`/metrics` (app/api/monitoring.py) gives the same figures to Prometheus / Grafana.
"""

from __future__ import annotations

import bisect
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.db.models import PerfBucket

# Upper bounds in milliseconds (CLS is recorded x1000, so 100 = 0.1). The last is "more".
HISTOGRAM_BOUNDS: tuple[float, ...] = (
    5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10_000, 30_000, 60_000, 120_000,
)  # fmt: skip
INF_INDEX = len(HISTOGRAM_BOUNDS)  # the "more than 120 s" bucket

MINUTE = 60
HOUR = 3600
KEEP_MINUTES = timedelta(days=2)
KEEP_HOURS = timedelta(days=30)

KINDS = ("http", "job", "model", "vital")
VITALS = ("LCP", "INP", "CLS", "FCP", "TTFB")
# Google's thresholds (web.dev/vitals): good up to the first, poor above the second (p75).
VITAL_THRESHOLDS: dict[str, tuple[float, float]] = {
    "LCP": (2500, 4000),
    "INP": (200, 500),
    "CLS": (100, 250),  # x1000
    "FCP": (1800, 3000),
    "TTFB": (800, 1800),
}


@dataclass
class Stats:
    count: int = 0
    errors: int = 0
    total: float = 0.0
    maximum: float = 0.0
    buckets: list[int] = field(default_factory=lambda: [0] * (INF_INDEX + 1))

    def add(self, ms: float, error: bool = False) -> None:
        self.count += 1
        self.errors += int(error)
        self.total += ms
        self.maximum = max(self.maximum, ms)
        self.buckets[bisect.bisect_left(HISTOGRAM_BOUNDS, ms)] += 1

    def merge(self, other: Stats) -> None:
        self.count += other.count
        self.errors += other.errors
        self.total += other.total
        self.maximum = max(self.maximum, other.maximum)
        b = list(other.buckets) + [0] * (INF_INDEX + 1 - len(other.buckets))
        self.buckets = [x + y for x, y in zip(self.buckets, b, strict=False)]

    def percentile(self, p: float) -> float | None:
        """The bucket bound below which p% of values fall (the maximum for the last bucket)."""
        if self.count == 0:
            return None
        rank = p / 100 * self.count
        seen = 0
        for i, n in enumerate(self.buckets):
            seen += n
            if seen >= rank and n:
                return float(HISTOGRAM_BOUNDS[i]) if i < INF_INDEX else self.maximum
        return self.maximum

    @property
    def mean(self) -> float | None:
        return self.total / self.count if self.count else None

    @property
    def error_rate(self) -> float:
        return self.errors / self.count if self.count else 0.0

    def summary(self) -> dict[str, Any]:
        def r(v: float | None) -> float | None:
            return None if v is None else round(min(v, self.maximum), 1)

        return {
            "count": self.count,
            "errors": self.errors,
            "error_rate": round(self.error_rate, 4),
            "mean": r(self.mean),
            "p50": r(self.percentile(50)),
            "p75": r(self.percentile(75)),
            "p95": r(self.percentile(95)),
            "p99": r(self.percentile(99)),
            "max": round(self.maximum, 1),
        }

    @classmethod
    def of(cls, row: PerfBucket) -> Stats:
        s = cls(row.count, row.errors, row.total, row.maximum)
        s.buckets = [0] * (INF_INDEX + 1)
        for i, n in enumerate(row.buckets or []):
            if i <= INF_INDEX:
                s.buckets[i] = n
        return s


def _minute(ts: float) -> datetime:
    return datetime.fromtimestamp(ts - ts % MINUTE, UTC)


class Recorder:
    """Thread-safe: request handlers, worker threads and the event loop all record here."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: dict[tuple[datetime, str, str], Stats] = {}
        self._lifetime: dict[tuple[str, str], Stats] = {}  # since start, for /metrics

    def observe(
        self, kind: str, name: str, ms: float, *, error: bool = False, at: float | None = None
    ) -> None:
        key = (_minute(at if at is not None else time.time()), kind, name[:160])
        with self._lock:
            self._pending.setdefault(key, Stats()).add(ms, error)
            self._lifetime.setdefault((kind, name[:160]), Stats()).add(ms, error)

    def take(self) -> dict[tuple[datetime, str, str], Stats]:
        with self._lock:
            pending, self._pending = self._pending, {}
        return pending

    def lifetime(self) -> dict[tuple[str, str], Stats]:
        with self._lock:
            return {k: _copy(v) for k, v in self._lifetime.items()}

    def clear(self) -> None:
        with self._lock:
            self._pending.clear()
            self._lifetime.clear()


def _copy(s: Stats) -> Stats:
    c = Stats(s.count, s.errors, s.total, s.maximum)
    c.buckets = list(s.buckets)
    return c


RECORDER = Recorder()


class timed:  # noqa: N801 - used as `with timed("job", "nurture"):`
    """Time a block; an exception counts as an error (and is raised again)."""

    def __init__(self, kind: str, name: str) -> None:
        self.kind, self.name = kind, name

    def __enter__(self) -> timed:
        self._t = time.perf_counter()
        return self

    def __exit__(self, exc_type, *_: object) -> None:  # noqa: ANN001
        RECORDER.observe(
            self.kind, self.name, (time.perf_counter() - self._t) * 1000, error=exc_type is not None
        )


# ------------------------------------------------------------------ storage


def _upsert(session: Session, start: datetime, span: int, kind: str, name: str, stats: Stats) -> None:
    row = session.get(PerfBucket, (start, span, kind, name))
    if row is None:
        session.add(
            PerfBucket(
                start=start, span=span, kind=kind, name=name, count=stats.count, errors=stats.errors,
                total=stats.total, maximum=stats.maximum, buckets=list(stats.buckets),
            )
        )  # fmt: skip
        return
    merged = Stats.of(row)
    merged.merge(stats)
    row.count, row.errors, row.total, row.maximum = merged.count, merged.errors, merged.total, merged.maximum
    row.buckets = list(merged.buckets)


def flush(session: Session, recorder: Recorder = RECORDER) -> int:
    """Write what was measured since the last flush. Returns the number of rows touched."""
    pending = recorder.take()
    for (start, kind, name), stats in pending.items():
        _upsert(session, start, MINUTE, kind, name, stats)
    session.flush()
    return len(pending)


def rollup(session: Session, now: datetime | None = None) -> int:
    """Minute rows older than two days become hour rows; hour rows older than 30 days go."""
    now = now or utcnow()
    old = session.scalars(
        select(PerfBucket).where(PerfBucket.span == MINUTE, PerfBucket.start < now - KEEP_MINUTES)
    ).all()
    hours: dict[tuple[datetime, str, str], Stats] = {}
    for row in old:
        hour = row.start.replace(minute=0, second=0, microsecond=0)
        hours.setdefault((hour, row.kind, row.name), Stats()).merge(Stats.of(row))
        session.delete(row)
    session.flush()
    for (start, kind, name), stats in hours.items():
        _upsert(session, start, HOUR, kind, name, stats)
    session.execute(delete(PerfBucket).where(PerfBucket.span == HOUR, PerfBucket.start < now - KEEP_HOURS))
    session.flush()
    return len(old)


# ------------------------------------------------------------------ reading


def _rows(session: Session, kind: str, since: datetime, until: datetime) -> Iterable[PerfBucket]:
    return session.scalars(
        select(PerfBucket).where(PerfBucket.kind == kind, PerfBucket.start >= since, PerfBucket.start < until)
    ).all()


def by_name(session: Session, kind: str, since: datetime, until: datetime | None = None) -> dict[str, Stats]:
    until = until or utcnow() + timedelta(minutes=1)
    out: dict[str, Stats] = {}
    for row in _rows(session, kind, since, until):
        out.setdefault(row.name, Stats()).merge(Stats.of(row))
    return out


def overall(session: Session, kind: str, since: datetime, until: datetime | None = None) -> Stats:
    total = Stats()
    for s in by_name(session, kind, since, until).values():
        total.merge(s)
    return total


def series(
    session: Session, kind: str, since: datetime, step: timedelta, until: datetime | None = None
) -> list[dict[str, Any]]:
    """Per `step` (e.g. 5 minutes, 1 hour): count, errors and p95, for a chart."""
    until = until or utcnow()
    slots: dict[datetime, Stats] = {}
    seconds = step.total_seconds()
    for row in _rows(session, kind, since, until + timedelta(minutes=1)):
        ts = row.start.timestamp()
        slot = datetime.fromtimestamp(ts - (ts - since.timestamp()) % seconds, UTC)
        slots.setdefault(slot, Stats()).merge(Stats.of(row))
    out = []
    t = since
    while t <= until:
        s = slots.get(t, Stats())
        out.append({"at": t, "count": s.count, "errors": s.errors, "p95": s.percentile(95)})
        t += step
    return out


def vital_rating(name: str, p75: float | None) -> str:
    if p75 is None or name not in VITAL_THRESHOLDS:
        return "none"
    good, poor = VITAL_THRESHOLDS[name]
    return "good" if p75 <= good else "poor" if p75 > poor else "needs_improvement"
