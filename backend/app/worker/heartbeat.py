"""When the background worker last made progress (Week 11): a loop round or one event handled.

Kept in memory (one server process), so checking it costs nothing. The System page
and /api/health call the worker stuck when it has not moved for WORKER_STALE_SECONDS.
"""

from __future__ import annotations

import time

_last: float | None = None


def beat() -> None:
    global _last  # noqa: PLW0603
    _last = time.monotonic()


def seconds_since() -> float | None:
    return None if _last is None else time.monotonic() - _last


def reset() -> None:
    global _last  # noqa: PLW0603
    _last = None
