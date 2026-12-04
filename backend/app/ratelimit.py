"""Request rate limits for the whole API (Week 13, D-073).

Pure ASGI, in memory (one server process, D-007). A token bucket per caller:
- /api/...: per sign-in token (each session), or per address when signed out:
  API_RATE_LIMIT_PER_MINUTE (600: ten a second, far above what a person clicking can do);
- /webhooks/...: per address, WEBHOOK_RATE_LIMIT_PER_MINUTE (2400: Meta sends bursts);
- /api/health, the dashboard's files and the live-updates socket are not limited.
Over the limit: 429 with Retry-After. Sign-in, password reset and codes have their own,
much lower limits on top (SignInGuard, AccountService).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time

from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger(__name__)

_MAX_KEYS = 20_000


class _Bucket:
    __slots__ = ("tokens", "at", "warned")

    def __init__(self, tokens: float, at: float) -> None:
        self.tokens, self.at, self.warned = tokens, at, False


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp, api_per_minute: int, webhook_per_minute: int) -> None:
        self.app = app
        self.limits = {"api": api_per_minute, "wh": webhook_per_minute}
        self.buckets: dict[str, _Bucket] = {}

    def _key(self, scope: Scope) -> tuple[str, int] | None:
        path: str = scope.get("path", "")
        client = (scope.get("client") or ("?", 0))[0]
        if path.startswith("/webhooks/"):
            return f"wh:{client}", self.limits["wh"]
        if not path.startswith("/api/") or path == "/api/health":
            return None
        for name, value in scope.get("headers", []):
            if name == b"authorization" and value[:7].lower() == b"bearer ":
                return "t:" + hashlib.sha256(value[7:]).hexdigest()[:24], self.limits["api"]
        return f"ip:{client}", self.limits["api"]

    def take(self, key: str, per_minute: int, now: float | None = None) -> float:
        """Use one request; return 0 if allowed, else seconds until one is available."""
        now = time.monotonic() if now is None else now
        rate = per_minute / 60.0
        b = self.buckets.get(key)
        if b is None:
            if len(self.buckets) >= _MAX_KEYS:
                self._forget_idle(now)
            b = self.buckets[key] = _Bucket(float(per_minute), now)
        b.tokens = min(float(per_minute), b.tokens + (now - b.at) * rate)
        b.at = now
        if b.tokens >= 1:
            b.tokens -= 1
            b.warned = False
            return 0.0
        if not b.warned:
            b.warned = True
            log.warning("rate limit reached", extra={"key": key.split(":")[0], "per_minute": per_minute})
        return (1 - b.tokens) / rate

    def _forget_idle(self, now: float) -> None:
        for key in [k for k, b in self.buckets.items() if now - b.at > 120]:
            del self.buckets[key]
        while len(self.buckets) >= _MAX_KEYS:  # still full: drop the oldest
            del self.buckets[min(self.buckets, key=lambda k: self.buckets[k].at)]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        found = self._key(scope)
        if found is None or found[1] <= 0:
            await self.app(scope, receive, send)
            return
        wait = self.take(*found)
        if not wait:
            await self.app(scope, receive, send)
            return
        body = json.dumps({"detail": "Too many requests. Wait a moment and try again."}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"retry-after", str(max(1, math.ceil(wait))).encode()),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
