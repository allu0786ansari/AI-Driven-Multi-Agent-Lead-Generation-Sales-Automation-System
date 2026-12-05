"""One place that turns rule errors into HTTP responses (services know nothing about HTTP)."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.auth.security import PasswordPolicyError
from app.domain.errors import AuthenticationFailed, DomainError, TooManyAttempts


def _domain_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    headers = {"WWW-Authenticate": "Bearer"} if isinstance(exc, AuthenticationFailed) else None
    if isinstance(exc, TooManyAttempts):
        headers = {"Retry-After": str(exc.retry_after)}
    return JSONResponse({"detail": exc.message}, status_code=exc.status_code, headers=headers)


def _password_policy(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=422)


def _busy(_: Request, exc: Exception) -> JSONResponse:
    """SQLite: another change held the database longer than the busy timeout (D-055). Rare once the
    worker no longer holds it during model calls; the person can simply try again."""
    if isinstance(exc, OperationalError) and "database is locked" in str(exc):
        return JSONResponse(
            {"detail": "The server is busy for a moment. Please try again."},
            status_code=503,
            headers={"Retry-After": "2"},
        )
    raise exc


def unexpected_error(exc: Exception, trace: str) -> JSONResponse:
    """Week 13: anything the handlers above don't cover. The person gets one plain sentence with the
    trace ID; the log gets the traceback under the same ID (Settings -> System lists the newest)."""
    # Week 14: already captured by the error tracker (with the route and person), so marked "tracked".
    logging.getLogger("app.errors").error(
        "unexpected error: %s", type(exc).__name__, exc_info=exc, extra={"tracked": True}
    )
    code = f" If it keeps happening, tell your admin the code {trace}." if trace and trace != "-" else ""
    return JSONResponse(
        {"detail": f"Something went wrong on the server. Try again.{code}", "trace_id": trace},
        status_code=500,
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error)
    app.add_exception_handler(OperationalError, _busy)
    app.add_exception_handler(PasswordPolicyError, _password_policy)
