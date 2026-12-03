"""When repeated failed sign-ins lock an email or an address out (Week 9, D-052).

Pure rules; app/services/sign_in_guard.py applies them to the sign_in_attempts table.

- Per email: after 5 wrong passwords in a row, that email is locked for 15 minutes
  from the last failure; each further failure locks it again, for 1 hour from 10 in
  a row and 24 hours from 15. A successful sign-in, or an admin's unlock (or
  password reset), starts the count again. Failures older than 24 hours don't count.
  Unknown emails are counted the same way, so the answer never shows whether an
  account exists.
- Per address (IP): 30 failures within 15 minutes refuse every sign-in from it
  until the oldest of those is 15 minutes old. This stops one machine trying many
  emails.
While locked, the password is not checked at all, so guessing gets nowhere.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class LockoutPolicy:
    failures_before_lock: int = 5
    # (failures in a row, lock length), checked from the longest
    steps: tuple[tuple[int, timedelta], ...] = (
        (15, timedelta(hours=24)),
        (10, timedelta(hours=1)),
        (5, timedelta(minutes=15)),
    )
    count_window: timedelta = timedelta(hours=24)  # failures older than this are forgotten
    ip_max_failures: int = 30
    ip_window: timedelta = timedelta(minutes=15)

    def lock_length(self, failures_in_a_row: int) -> timedelta | None:
        for at_least, length in self.steps:
            if failures_in_a_row >= at_least:
                return length
        return None

    def email_locked_until(self, failures_in_a_row: int, last_failure_at: datetime | None) -> datetime | None:
        length = self.lock_length(failures_in_a_row)
        if length is None or last_failure_at is None:
            return None
        return last_failure_at + length

    def ip_locked_until(self, recent_failures: list[datetime]) -> datetime | None:
        """`recent_failures`: this address's failures within ip_window, newest first."""
        if len(recent_failures) < self.ip_max_failures:
            return None
        return recent_failures[self.ip_max_failures - 1] + self.ip_window

    def starts_lock(self, failures_in_a_row: int) -> bool:
        """This failure is the one that starts a longer lock (for the audit log)."""
        return any(failures_in_a_row == at_least for at_least, _ in self.steps)


POLICY = LockoutPolicy()


def minutes_text(until: datetime, now: datetime) -> str:
    minutes = max(1, int((until - now).total_seconds() + 59) // 60)
    if minutes >= 120:
        return f"{round(minutes / 60)} hours"
    return "1 minute" if minutes == 1 else f"{minutes} minutes"
