"""Applies the lockout rules (app/domain/sign_in.py) to the sign_in_attempts table (Week 9, D-052)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.db.enums import SignInOutcome
from app.db.models import SignInAttempt
from app.domain.sign_in import POLICY, LockoutPolicy

KEEP_FOR = timedelta(days=30)


@dataclass(frozen=True)
class LockState:
    locked_until: datetime | None
    failures_in_a_row: int
    by: str = ""  # "email" | "address"

    @property
    def locked(self) -> bool:
        return self.locked_until is not None


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class SignInGuard:
    def __init__(self, session: Session, policy: LockoutPolicy = POLICY) -> None:
        self._session = session
        self._policy = policy

    @staticmethod
    def normalise(email: str) -> str:
        return email.strip().lower()[:255]

    def _email_state(self, email: str, now: datetime) -> LockState:
        since = now - self._policy.count_window
        rows = self._session.execute(
            select(SignInAttempt.outcome, SignInAttempt.created_at)
            .where(SignInAttempt.email == email, SignInAttempt.created_at >= since)
            .order_by(SignInAttempt.created_at.desc())
        ).all()
        failures, last_failure = 0, None
        for outcome, at in rows:
            if outcome in (SignInOutcome.SUCCESS, SignInOutcome.UNLOCKED):
                break
            if outcome == SignInOutcome.FAILURE:
                failures += 1
                last_failure = last_failure or _aware(at)
        until = self._policy.email_locked_until(failures, last_failure)
        if until is not None and until <= now:
            until = None
        return LockState(until, failures, "email")

    def _ip_state(self, ip: str, now: datetime) -> LockState:
        if not ip:
            return LockState(None, 0)
        recent = [
            _aware(at)
            for at in self._session.scalars(
                select(SignInAttempt.created_at)
                .where(
                    SignInAttempt.ip == ip,
                    SignInAttempt.outcome == SignInOutcome.FAILURE,
                    SignInAttempt.created_at >= now - self._policy.ip_window,
                )
                .order_by(SignInAttempt.created_at.desc())
                .limit(self._policy.ip_max_failures)
            )
        ]
        until = self._policy.ip_locked_until(recent)
        if until is not None and until <= now:
            until = None
        return LockState(until, len(recent), "address")

    def state(self, email: str, ip: str = "", now: datetime | None = None) -> LockState:
        """Locked or not, for this email from this address. The longer lock wins."""
        now = now or utcnow()
        by_email = self._email_state(self.normalise(email), now)
        by_ip = self._ip_state(ip, now)
        locks = [s for s in (by_email, by_ip) if s.locked]
        if not locks:
            return by_email
        return max(locks, key=lambda s: s.locked_until)  # type: ignore[arg-type, return-value]

    def record(self, email: str, ip: str, outcome: SignInOutcome, now: datetime | None = None) -> None:
        self._session.add(
            SignInAttempt(
                email=self.normalise(email), ip=(ip or "")[:64], outcome=outcome, created_at=now or utcnow()
            )
        )
        self._session.flush()

    def unlock(self, email: str) -> None:
        """An admin cleared the lock (or reset the password): the count starts again."""
        self.record(email, "", SignInOutcome.UNLOCKED)

    def prune(self, now: datetime | None = None) -> int:
        cutoff = (now or utcnow()) - KEEP_FOR
        return self._session.execute(delete(SignInAttempt).where(SignInAttempt.created_at < cutoff)).rowcount
