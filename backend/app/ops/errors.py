"""The server's recent errors, for the System page and the "repeated errors" alert (D-059).

A logging handler keeps the last 50 ERROR/CRITICAL records in memory (already
masked: no phone numbers or emails) and the times of recent ones. Nothing is
written to the database, so logging an error can never fail because the database
is the problem.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock

from app.logging_config import mask_pii, trace_id_var

KEEP = 50
WINDOW_SECONDS = 15 * 60


@dataclass(frozen=True)
class ErrorRecord:
    at: datetime
    logger: str
    message: str
    trace_id: str


class RecentErrors(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self._records: deque[ErrorRecord] = deque(maxlen=KEEP)
        self._times: deque[float] = deque(maxlen=1000)
        self._lock_ = Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = mask_pii(record.getMessage())
            if record.exc_info and record.exc_info[1] is not None:
                text = f"{text}: {mask_pii(repr(record.exc_info[1]))}"
            item = ErrorRecord(
                datetime.fromtimestamp(record.created, UTC), record.name, text[:500], trace_id_var.get()
            )
            with self._lock_:
                self._records.append(item)
                self._times.append(time.monotonic())
        except Exception:  # noqa: BLE001 - a logging handler must never raise
            self.handleError(record)

    def latest(self, limit: int = 20) -> list[ErrorRecord]:
        with self._lock_:
            return list(reversed(self._records))[:limit]

    def count_recent(self, seconds: float = WINDOW_SECONDS) -> int:
        cutoff = time.monotonic() - seconds
        with self._lock_:
            return sum(1 for t in self._times if t >= cutoff)

    def clear(self) -> None:
        with self._lock_:
            self._records.clear()
            self._times.clear()


RECENT_ERRORS = RecentErrors()
