#!/usr/bin/env python3
"""Is a deployed lead desk working? (Week 14, D-083) - run after every deployment.

    python3 deploy/smoke.py https://desk.yourshop.in
    python3 deploy/smoke.py https://staging.desk.yourshop.in --commit 3f2a9c1 --sign-in
    python3 deploy/smoke.py https://localhost --insecure          # Caddy's own test certificate

Checks, in order (waits up to --wait seconds for the first one):
  1. /api/health answers 200 and is not "down"; with --commit, runs that commit
  2. the dashboard page loads, with the security headers (HSTS over https, CSP)
  3. the sign-in page loads (the dashboard's own routing)
  4. with --sign-in: SMOKE_EMAIL / SMOKE_PASSWORD sign in, /api/auth/me works, sign out

Only Python's standard library: it runs on a CI runner or any PC. Exit 0 = all good.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class SmokeError(RuntimeError):
    pass


def _get(
    url: str, ctx: ssl.SSLContext | None, *, data: bytes | None = None, headers: dict[str, str] | None = None
):  # noqa: ANN202
    req = urllib.request.Request(
        url, data=data, headers={"User-Agent": "lead-desk-smoke/1", **(headers or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:  # noqa: S310 - our own URL
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()), exc.read()


def check(
    base: str,
    *,
    commit: str = "",
    insecure: bool = False,
    wait: float = 120,
    sign_in: bool = False,
    say: Any = print,
) -> None:  # noqa: ANN401
    base = base.rstrip("/")
    ctx = ssl._create_unverified_context() if insecure else None  # noqa: S323 - localhost test certificate
    https = base.startswith("https://")

    # 1. health (the app may still be starting)
    deadline = time.monotonic() + wait
    while True:
        try:
            status, _, body = _get(f"{base}/api/health", ctx)
            health = json.loads(body or b"{}")
            if status == 200 and health.get("status") != "down":
                break
            problem = f"HTTP {status}, status {health.get('status')}"
        except (OSError, ValueError) as exc:
            problem = str(exc)
        if time.monotonic() > deadline:
            raise SmokeError(f"/api/health is not healthy after {wait:.0f} s: {problem}")
        time.sleep(3)
    say(f"ok  health: {health.get('status')}, version {health.get('version')}, env {health.get('env')}, "
        f"commit {health.get('commit') or '?'}")  # fmt: skip
    if commit:
        running = str(health.get("commit") or "")
        if not running or not (commit.startswith(running) or running.startswith(commit[: len(running)])):
            raise SmokeError(
                f"expected commit {commit[:12]}, the server runs {running or 'an unknown commit'}"
            )
        say(f"ok  runs commit {running}")

    # 2. the dashboard and its headers
    status, headers, body = _get(f"{base}/", ctx)
    lower = {k.lower(): v for k, v in headers.items()}
    if status != 200 or b"<title>Lead desk</title>" not in body:
        raise SmokeError(f"the dashboard page answered HTTP {status}")
    if "default-src 'self'" not in lower.get("content-security-policy", ""):
        raise SmokeError("the Content-Security-Policy header is missing")
    if https and "max-age=" not in lower.get("strict-transport-security", ""):
        raise SmokeError("the Strict-Transport-Security header is missing")
    say("ok  dashboard page and security headers")

    # 3. a dashboard route
    status, _, body = _get(f"{base}/login", ctx)
    if status != 200 or b"<title>Lead desk</title>" not in body:
        raise SmokeError(f"/login answered HTTP {status}")
    say("ok  sign-in page")

    # 4. a real sign-in
    if sign_in:
        email, password = os.environ.get("SMOKE_EMAIL", ""), os.environ.get("SMOKE_PASSWORD", "")
        if not email or not password:
            raise SmokeError("--sign-in needs SMOKE_EMAIL and SMOKE_PASSWORD")
        form = urllib.parse.urlencode({"username": email, "password": password}).encode()
        status, _, body = _get(
            f"{base}/api/auth/login", ctx, data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )  # fmt: skip
        if status != 200:
            raise SmokeError(f"signing in answered HTTP {status}")
        auth = {"Authorization": f"Bearer {json.loads(body)['access_token']}"}
        status, _, body = _get(f"{base}/api/auth/me", ctx, headers=auth)
        if status != 200:
            raise SmokeError(f"/api/auth/me answered HTTP {status}")
        _get(f"{base}/api/auth/logout", ctx, data=b"", headers=auth)
        say(f"ok  signed in as {json.loads(body).get('email')} and out again")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("url", help="the deployment's address, e.g. https://desk.yourshop.in")
    parser.add_argument("--commit", default="", help="the commit that must be running")
    parser.add_argument("--insecure", action="store_true", help="accept a self-signed certificate (testing)")
    parser.add_argument("--wait", type=float, default=120, help="seconds to wait for /api/health")
    parser.add_argument("--sign-in", action="store_true", help="also sign in (SMOKE_EMAIL, SMOKE_PASSWORD)")
    args = parser.parse_args(argv)
    try:
        check(args.url, commit=args.commit, insecure=args.insecure, wait=args.wait, sign_in=args.sign_in)
    except SmokeError as exc:
        print(f"FAILED  {exc}", file=sys.stderr)
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
