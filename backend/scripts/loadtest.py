"""A busy day, compressed: a team working the dashboard while customers write in (Week 11).

Run it against a TEST server (it adds people, leads and messages), with the test model
made slow like a real local one:

    # window 1 (backend folder): a throwaway database and a slow test model
    $env:DATABASE_URL = "sqlite:///data/load.db"; $env:LLM_PROVIDER = "fake"
    $env:FAKE_LLM_DELAY_SECONDS = "20"
    python -m alembic upgrade head
    python -m scripts.create_user --email owner@store.test --business-name "Load test" `
        --password load-test-pass-1
    python -m scripts.load_catalog
    python -m uvicorn app.main:app
    # window 2
    python -m scripts.loadtest --minutes 5 --salespeople 10 --customers-per-minute 2

What it does (all through the public API, like real users):
  - adds N salespeople (each changes the temporary password, like a first sign-in);
  - customers: WhatsApp messages at the given rate, from new and returning numbers;
  - the admin: gives out unassigned leads every few seconds, looks at Analytics;
  - each salesperson: refreshes the inbox and alerts, opens leads, replies, changes
    status, takes over and hands back - with a few seconds' thought between actions.

It reports, per kind of request: how many, the median and 95th-percentile time, the
slowest, and any server errors (5xx), conflicts (409) and "busy" answers (503).
Then the customers' side: how long each message waited for the assistant's reply.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from app.config import get_settings
from app.dev import payloads as p
from app.webhooks.signature import SIGNATURE_HEADER, compute_signature

QUESTIONS = [
    "Price of the air fryer?",
    "Do you have a mixer grinder under 5000?",
    "Need 2 pressure cookers, delivery to Pune this week",
    "Is the 5L air fryer in stock?",
    "Can someone call me?",
    "What is the warranty on the induction cooktop?",
    "ok thanks",
    "Kettle price?",
]


@dataclass
class Stats:
    times: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    codes: dict[str, dict[int, int]] = field(default_factory=lambda: defaultdict(lambda: defaultdict(int)))
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, what: str, seconds: float, code: int) -> None:
        with self.lock:
            self.times[what].append(seconds)
            self.codes[what][code] += 1


class Client:
    def __init__(self, base: str, stats: Stats, token: str | None = None) -> None:
        self.http = httpx.Client(base_url=base, timeout=60, verify=False)  # noqa: S501 - local test certs
        self.stats = stats
        self.token = token

    def call(self, what: str, method: str, path: str, **kw: Any) -> httpx.Response | None:
        headers = kw.pop("headers", {})
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        started = time.monotonic()
        try:
            resp = self.http.request(method, path, headers=headers, **kw)
        except httpx.HTTPError:
            self.stats.add(what, time.monotonic() - started, 0)
            return None
        self.stats.add(what, time.monotonic() - started, resp.status_code)
        return resp


def sign_in(base: str, stats: Stats, email: str, password: str) -> Client:
    c = Client(base, stats)
    resp = c.call("sign in", "POST", "/api/auth/login", data={"username": email, "password": password})
    if resp is None or resp.status_code != 200:
        raise SystemExit(f"cannot sign in as {email}: {resp.text if resp is not None else 'no answer'}")
    c.token = resp.json()["access_token"]
    return c


def add_salespeople(admin: Client, n: int, run_id: str) -> list[tuple[str, str]]:
    people = []
    for i in range(n):
        email = f"load{run_id}-{i}@store.test"
        resp = admin.call("team: add", "POST", "/api/team", json={"email": email, "name": f"Sales {i}"})
        if resp is None or resp.status_code != 201:
            raise SystemExit(f"could not add {email}: {resp.text if resp is not None else 'no answer'}")
        temp = resp.json()["temporary_password"]
        c = Client(admin.http.base_url, admin.stats)
        r = c.call("sign in", "POST", "/api/auth/login", data={"username": email, "password": temp})
        c.token = r.json()["access_token"]
        new = f"Load-test-{uuid.uuid4().hex[:10]}"
        c.call("password", "POST", "/api/auth/password", json={"current_password": temp, "new_password": new})
        people.append((email, new))
    return people


def customer_loop(base: str, stats: Stats, secret: str, per_minute: float, stop: float, sent: list) -> None:
    c = Client(base, stats)
    phones = [f"9198{random.randint(10**7, 10**8 - 1)}" for _ in range(200)]
    while time.monotonic() < stop:
        phone = random.choice(phones[: max(5, len(sent) // 2 + 5)])  # some customers write again
        payload = p.whatsapp_text(
            from_phone=phone, text=random.choice(QUESTIONS), name=f"Customer {phone[-4:]}"
        )
        body = json.dumps(payload).encode()
        c.call(
            "webhook (Meta)", "POST", "/webhooks/whatsapp", content=body,
            headers={"Content-Type": "application/json", SIGNATURE_HEADER: compute_signature(body, secret)},
        )  # fmt: skip
        sent.append(phone)
        time.sleep(random.expovariate(per_minute / 60))


def admin_loop(admin: Client, stop: float) -> None:
    while time.monotonic() < stop:
        resp = admin.call(
            "leads: unassigned", "GET", "/api/leads", params={"view": "unassigned", "limit": 20}
        )
        people = admin.call("assignees", "GET", "/api/leads-assignees")
        if resp is not None and resp.status_code == 200 and people is not None and people.status_code == 200:
            free = [x for x in people.json() if x.get("has_room")]
            for lead in resp.json()[:5]:
                if not free:
                    break
                who = random.choice(free)
                admin.call(
                    "lead: assign",
                    "POST",
                    f"/api/leads/{lead['lead_id']}/assign",
                    json={"user_id": who["user_id"]},
                )
        if random.random() < 0.2:
            admin.call("analytics", "GET", "/api/analytics/summary", params={"days": 30})
        if random.random() < 0.2:
            admin.call("performance: team", "GET", "/api/performance/team", params={"days": 30})
        time.sleep(random.uniform(3, 6))


def salesperson_loop(c: Client, stop: float) -> None:
    while time.monotonic() < stop:
        resp = c.call("leads: inbox", "GET", "/api/leads", params={"view": "open", "limit": 50})
        c.call("leads: counts", "GET", "/api/leads/counts")
        c.call("alerts: unread", "GET", "/api/notifications/unread-count")
        leads = resp.json() if resp is not None and resp.status_code == 200 else []
        if leads:
            lead = random.choice(leads)
            lid = lead["lead_id"]
            c.call("lead: open", "GET", f"/api/leads/{lid}")
            roll = random.random()
            if roll < 0.35:
                c.call(
                    "lead: reply",
                    "POST",
                    f"/api/leads/{lid}/message",
                    json={"text": "Sure, sending details now."},
                )
            elif roll < 0.5:
                c.call(
                    "lead: status",
                    "PATCH",
                    f"/api/leads/{lid}",
                    json={"status": random.choice(["contacted", "warm"])},
                )
            elif roll < 0.6:
                c.call("lead: take over", "POST", f"/api/leads/{lid}/takeover")
                c.call("lead: hand back", "POST", f"/api/leads/{lid}/release")
        time.sleep(random.uniform(2, 6))


def reply_delays(admin: Client) -> tuple[list[float], int, int]:
    """Seconds from each customer message to the assistant's next message (server clock)."""
    delays: list[float] = []
    unanswered = 0
    with_person = 0
    leads: list[dict[str, Any]] = []
    while True:
        page = admin.call(
            "report", "GET", "/api/leads", params={"view": "all", "limit": 100, "offset": len(leads)}
        )
        if page is None or page.status_code != 200 or not page.json():
            break
        leads += page.json()
    for lead in leads:
        detail = admin.call("report", "GET", f"/api/leads/{lead['lead_id']}")
        if detail is None or detail.status_code != 200:
            continue
        msgs = sorted(detail.json()["messages"], key=lambda m: m["timestamp"])
        for i, m in enumerate(msgs):
            if m["direction"] != "inbound":
                continue
            # The first answer from anyone: the assistant, or a salesperson who took the chat over.
            reply = next((r for r in msgs[i + 1 :] if r["direction"] == "outbound"), None)
            nxt_in = next((r for r in msgs[i + 1 :] if r["direction"] == "inbound"), None)
            if reply is None:
                if detail.json().get("is_human_takeover"):
                    with_person += 1  # handed to a salesperson on purpose (asked for a call ...)
                else:
                    unanswered += 1
                continue
            if nxt_in is not None and nxt_in["timestamp"] < reply["timestamp"]:
                continue  # answered together with the customer's next message
            t0 = datetime.fromisoformat(m["timestamp"])
            out_at = reply.get("sent_at") or reply["timestamp"]  # when it actually went out (Week 11)
            delays.append((datetime.fromisoformat(out_at) - t0).total_seconds())
    return delays, unanswered, with_person


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


def report(stats: Stats) -> dict[str, Any]:
    rows = {}
    print(f"\n{'request':<22}{'count':>7}{'median':>9}{'p95':>9}{'max':>9}   answers")
    for what in sorted(stats.times):
        t = stats.times[what]
        codes = dict(sorted(stats.codes[what].items()))
        rows[what] = {
            "count": len(t), "median_s": round(statistics.median(t), 3), "p95_s": round(pct(t, 0.95), 3),
            "max_s": round(max(t), 3), "codes": codes,
        }  # fmt: skip
        r = rows[what]
        print(f"{what:<22}{r['count']:>7}{r['median_s']:>9.3f}{r['p95_s']:>9.3f}{r['max_s']:>9.3f}   {codes}")
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--email", default="owner@store.test")
    ap.add_argument("--password", default="load-test-pass-1")
    ap.add_argument("--minutes", type=float, default=5)
    ap.add_argument("--salespeople", type=int, default=10)
    ap.add_argument("--customers-per-minute", type=float, default=2)
    ap.add_argument("--burst", type=int, default=0, help="also send this many messages at once at the start")
    ap.add_argument(
        "--settle", type=float, default=120, help="seconds to let the assistant catch up at the end"
    )
    ap.add_argument("--json", help="write the results here")
    args = ap.parse_args(argv)

    stats = Stats()
    secret = get_settings().meta_app_secret
    admin = sign_in(args.url, stats, args.email, args.password)
    run_id = uuid.uuid4().hex[:6]
    people = add_salespeople(admin, args.salespeople, run_id)
    sales = [sign_in(args.url, stats, e, pw) for e, pw in people]
    print(f"{len(sales)} salespeople signed in; running {args.minutes} minutes")

    stop = time.monotonic() + args.minutes * 60
    sent: list[str] = []
    threads = [
        threading.Thread(
            target=customer_loop, args=(args.url, stats, secret, args.customers_per_minute, stop, sent)
        )
    ]
    threads.append(threading.Thread(target=admin_loop, args=(admin, stop)))
    threads += [threading.Thread(target=salesperson_loop, args=(c, stop)) for c in sales]
    if args.burst:
        burst = Client(args.url, stats)
        for i in range(args.burst):
            payload = p.whatsapp_text(
                from_phone=f"91977{run_id[:3].encode().hex()[:3]}{i:04d}", text=random.choice(QUESTIONS)
            )
            body = json.dumps(payload).encode()
            signed = {"Content-Type": "application/json", SIGNATURE_HEADER: compute_signature(body, secret)}
            burst.call("webhook (Meta)", "POST", "/webhooks/whatsapp", content=body, headers=signed)
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print(
        f"customers sent {len(sent) + args.burst} messages; "
        f"letting the assistant catch up ({args.settle:.0f} s)"
    )
    time.sleep(args.settle)

    rows = report(stats)
    delays, unanswered, with_person = reply_delays(admin)
    within_60 = sum(1 for d in delays if d <= 60) / len(delays) * 100 if delays else 0.0
    print(
        f"\nAssistant replies: {len(delays)} measured, "
        f"median {statistics.median(delays) if delays else 0:.1f} s, "
        f"95th percentile {pct(delays, 0.95):.1f} s, slowest {max(delays) if delays else 0:.1f} s, "
        f"{within_60:.0f}% within 60 s, {unanswered} not answered yet, "
        f"{with_person} waiting for a salesperson (handed over on purpose)"
    )
    errors = sum(
        n for codes in stats.codes.values() for c, n in codes.items() if c >= 500 and c != 503 or c == 0
    )
    print(f"Server errors: {errors}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "args": vars(args), "requests": rows,
                    "replies": {"count": len(delays),
                                "median_s": statistics.median(delays) if delays else None,
                                "p95_s": pct(delays, 0.95), "max_s": max(delays) if delays else None,
                                "within_60s_pct": within_60, "unanswered": unanswered,
                                "with_person": with_person},
                    "server_errors": errors,
                },
                f, indent=2,
            )  # fmt: skip
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
