"""Save the work so far before a slow outside call (Week 10, D-055).

SQLite lets one transaction write at a time. A worker that has written something
(the customer's message) and then waits 10-60 seconds for the model would hold that
lock the whole time, and every click in the dashboard would wait for it and fail
after the busy timeout. So before calling the model, the worker commits what it has
done; the model runs with no lock held; and the reply is decided in a new
transaction with the lead read again (a salesperson may have taken over meanwhile).

Only the worker allows checkpoints (`checkpoints_allowed()`): elsewhere (an API
request, a test calling an agent directly) `checkpoint()` does nothing, so those
callers keep one transaction. Work after a checkpoint must be safe to redo: if it
fails, the event is retried and finds its message already stored (capture is
idempotent by the platform's message ID) and its reply key already used.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy.orm import Session

_allowed: ContextVar[bool] = ContextVar("checkpoints_allowed", default=False)


@contextmanager
def checkpoints_allowed() -> Iterator[None]:
    token = _allowed.set(True)
    try:
        yield
    finally:
        _allowed.reset(token)


def checkpoint(session: Session) -> bool:
    """Commit now if the caller allows it. Returns True if it committed."""
    if not _allowed.get():
        return False
    session.commit()
    return True
