"""Errors raised by the rules and services; the API turns each into one HTTP status.

Services never raise HTTPException: they don't know they are behind HTTP (the
worker and the command-line scripts call them too). app/api/errors.py maps
these to responses in one place.
"""

from __future__ import annotations


class DomainError(Exception):
    """Base class. `message` is safe to show to the person using the dashboard."""

    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFound(DomainError):
    status_code = 404


class PermissionDenied(DomainError):
    status_code = 403


class Conflict(DomainError):
    """The request clashes with the current state (e.g. that email is already used)."""

    status_code = 409


class RuleViolation(DomainError):
    """A business rule says no (e.g. the last admin cannot be removed)."""

    status_code = 422


class AuthenticationFailed(DomainError):
    status_code = 401


class TooManyAttempts(DomainError):
    """Locked out for now (Week 9: repeated failed sign-ins). `retry_after` in seconds."""

    status_code = 429

    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.retry_after = max(1, retry_after)
