"""HTTP hardening for every response and request (Week 11, D-058).

Security headers
  The dashboard keeps its sign-in token in the browser's storage (D-022), so the
  main defence against a script injected into the page is a strict Content
  Security Policy: only the dashboard's own files may run, nothing inline, no
  other site may frame it, and it talks only to this server. The interactive API
  docs (/docs, off in production) load their files from a CDN, so they get no CSP.

  HSTS (browsers use HTTPS only, for a year) is sent when the request arrived over
  HTTPS - behind Caddy that is known from X-Forwarded-Proto (uvicorn --proxy-headers).

  API answers are never cached (they hold customer data); the dashboard's hashed
  files are cached for a year, index.html never (so an update shows at once).

Request size
  Bodies over MAX_REQUEST_MB are refused with 413 before they are read, whether or
  not the client sent a Content-Length. Meta's webhooks are a few KB; the largest
  legitimate body is a catalog import (2 MB).
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

CSP = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        # No inline styles either: React sets style properties from script, which CSP allows.
        # Checked in a browser on every page (Week 11): no violations.
        "style-src 'self'",
        "img-src 'self' data: blob:",
        "font-src 'self'",
        "connect-src 'self'",  # API calls and the live-updates WebSocket (same host)
        "worker-src 'self'",
        "manifest-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "object-src 'none'",
    ]
)

BASE_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
HSTS = "max-age=31536000"
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")


def headers_for(path: str, scheme: str, status: int, staging: bool = False) -> dict[str, str]:
    """The security and caching headers for one response."""
    out = dict(BASE_HEADERS)
    if staging:  # Week 14 (D-082): a staging copy must never show up in search results
        out["X-Robots-Tag"] = "noindex, nofollow"
    if not path.startswith(DOCS_PATHS):
        out["Content-Security-Policy"] = CSP
    if scheme == "https":
        out["Strict-Transport-Security"] = HSTS
    if path.startswith(("/api/", "/webhooks/")) or status >= 400:
        out["Cache-Control"] = "no-store"
    elif path.startswith("/assets/"):
        out["Cache-Control"] = "public, max-age=31536000, immutable"  # file names carry a hash
    else:
        out["Cache-Control"] = "no-cache"  # index.html and friends: always check for a new version
    return out


class SecurityMiddleware:
    """Pure ASGI (no BaseHTTPMiddleware): adds headers, and limits request bodies as they stream in."""

    def __init__(self, app: ASGIApp, max_body_bytes: int, staging: bool = False) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.staging = staging

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope.get("path", "")
        scheme: str = scope.get("scheme", "http")
        limit = self.max_body_bytes

        declared = _content_length(scope)
        if declared is not None and declared > limit:
            await _too_large(scope, send, limit)
            return

        received = 0
        too_large = False

        async def limited_receive() -> Message:
            nonlocal received, too_large
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    too_large = True
                    scope[BODY_TOO_LARGE] = True  # Week 13: the 500 catch-all lets this one through
                    raise _BodyTooLarge
            return message

        started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                for name, value in headers_for(path, scheme, message["status"], self.staging).items():
                    key = name.lower().encode()
                    if key not in present:
                        headers.append((key, value.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, limited_receive, send_with_headers)
        except _BodyTooLarge:
            if not started:
                await _too_large(scope, send, limit)
        except Exception:
            if too_large and not started:  # the app wrapped our signal in its own error
                await _too_large(scope, send, limit)
                return
            raise


class _BodyTooLarge(Exception):
    pass


BODY_TOO_LARGE = "lead_desk.body_too_large"


def _content_length(scope: Scope) -> int | None:
    for name, value in scope.get("headers", []):
        if name == b"content-length":
            try:
                return int(value)
            except ValueError:
                return None
    return None


async def _too_large(scope: Scope, send: Send, limit: int) -> None:
    body = json.dumps({"detail": f"The request is too large (the limit is {limit // (1024 * 1024)} MB)."})
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    for name, value in headers_for(scope.get("path", ""), scope.get("scheme", "http"), 413).items():
        headers.append((name.lower().encode(), value.encode()))
    await send({"type": "http.response.start", "status": 413, "headers": headers})
    await send({"type": "http.response.body", "body": body.encode()})
