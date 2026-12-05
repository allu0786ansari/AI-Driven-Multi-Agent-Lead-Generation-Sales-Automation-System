"""Week 10 drills: every route's permissions, two businesses apart, and people acting at the same moment.

The concurrency drills force the worst interleaving on purpose: both requests read the
data before either writes (a barrier holds them there). That is what happens when two
admins click at the same moment.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.enums import LeadStatus
from app.db.models import CreditEntry, Lead, LeadAssignment, Message, User
from app.db.session import session_scope
from app.dev import payloads as p
from app.domain.errors import DomainError
from app.domain.principal import Principal
from app.llm.fake import FakeLLMClient
from app.services.team import ensure_referral_code
from app.worker.processor import run_once
from tests.conftest import add_member, login, register_business, signed_post

# Routes anyone may call, and routes a salesperson may use. Everything else is admin-only:
# a new route is refused to salespeople until someone decides otherwise here.
PUBLIC = {
    ("POST", "/api/auth/login"), ("GET", "/api/health"),
    # Week 13: signed out by nature (a forgotten password, an invitation); rate-limited
    ("POST", "/api/auth/forgot"), ("POST", "/api/auth/reset"), ("POST", "/api/auth/invite/check"),
    ("POST", "/api/auth/invite/accept"), ("POST", "/api/auth/password-check"),
    ("GET", "/api/mailbox"),  # 404 unless the test mailbox is on (never in production)
    ("GET", "/api/privacy"),  # the privacy notice is for customers
    # Week 14: dashboard errors and page-load times (the sign-in pages can fail too; no secrets)
    ("POST", "/api/client-errors"), ("POST", "/api/client-metrics"),
}  # fmt: skip
SIGNED_IN_ANY = {
    ("GET", "/api/auth/me"), ("POST", "/api/auth/password"),
    ("PATCH", "/api/auth/me"), ("POST", "/api/auth/email"), ("POST", "/api/auth/email/confirm"),  # Week 13
    ("POST", "/api/auth/email/verify"), ("POST", "/api/auth/email/verify/confirm"),
    # Week 14: your own devices, your own data, your own account
    ("GET", "/api/auth/sessions"), ("DELETE", "/api/auth/sessions/{session_id}"),
    ("POST", "/api/auth/sessions/end-others"), ("GET", "/api/auth/me/export"), ("POST", "/api/auth/me/delete"),
}  # fmt: skip
# Week 11: these end the session they are called with; checked signed-out here, signed-in in test_week11.
SIGN_OUT = {("POST", "/api/auth/logout"), ("POST", "/api/auth/logout-everywhere")}
FOR_SALESPEOPLE = {
    ("GET", "/api/leads"), ("GET", "/api/leads/counts"), ("GET", "/api/leads/{lead_id}"),
    ("PATCH", "/api/leads/{lead_id}"), ("POST", "/api/leads/{lead_id}/takeover"),
    ("POST", "/api/leads/{lead_id}/release"), ("POST", "/api/leads/{lead_id}/message"),
    ("POST", "/api/leads/{lead_id}/feedback"),
    ("GET", "/api/products"), ("GET", "/api/products/categories"), ("GET", "/api/products/search"),
    ("GET", "/api/products/export"), ("GET", "/api/templates"),
    ("GET", "/api/notifications"), ("GET", "/api/notifications/unread-count"), ("POST", "/api/notifications/read"),
    ("GET", "/api/me/alerts"), ("PUT", "/api/me/alerts"), ("POST", "/api/me/alerts/test"),
    ("GET", "/api/me/push"), ("POST", "/api/me/push"),  # Week 12: notifications on devices
    ("DELETE", "/api/me/push/{subscription_id}"),
    ("GET", "/api/performance/me"), ("GET", "/api/performance/me/referral"),
    ("GET", "/api/performance/me/referral/qr.svg"), ("GET", "/api/credits/policy"),
}  # fmt: skip


def _routes(client: TestClient) -> list[tuple[str, str]]:
    spec = client.app.openapi()
    return sorted(
        (method.upper(), path)
        for path, ops in spec["paths"].items()
        if path.startswith("/api/")
        for method in ops
    )


def _call(client: TestClient, method: str, path: str, headers: dict | None = None):  # noqa: ANN202
    url = re.sub(r"\{[^}]+\}", "x-missing", path)
    kwargs: dict[str, Any] = {"headers": headers or {}}
    if method in ("POST", "PUT", "PATCH"):
        kwargs["json"] = {}
    return client.request(method, url, **kwargs)


# ======================================================================= permissions


def test_every_route_needs_sign_in_and_the_right_role(
    client: TestClient, auth_headers: dict, sales_headers: dict
) -> None:
    routes = _routes(client)
    assert len(routes) > 60  # all the routers really are there
    unknown = (FOR_SALESPEOPLE | SIGNED_IN_ANY | PUBLIC | SIGN_OUT) - set(routes)
    assert not unknown, f"listed here but no such route: {unknown}"
    for method, path in routes:
        if (method, path) in PUBLIC:
            continue
        if (method, path) in SIGN_OUT:
            assert _call(client, method, path).status_code == 401, (method, path)
            continue
        anonymous = _call(client, method, path)
        assert anonymous.status_code == 401, (method, path, anonymous.status_code)
        sales = _call(client, method, path, sales_headers)
        if (method, path) in FOR_SALESPEOPLE | SIGNED_IN_ANY:
            assert sales.status_code != 403, (method, path, "salespeople need this")
        else:
            assert sales.status_code == 403, (method, path, sales.status_code)
        admin = _call(client, method, path, auth_headers)
        assert admin.status_code not in (401, 403), (method, path, admin.status_code)
        assert admin.status_code < 500 and sales.status_code < 500, (method, path)


def test_the_live_updates_socket_needs_a_valid_token(client: TestClient, auth_headers: dict) -> None:
    from starlette.websockets import WebSocketDisconnect

    for token in ("", "not-a-token"):
        with pytest.raises(WebSocketDisconnect) as gone:
            with client.websocket_connect(f"/ws/notifications?token={token}") as ws:
                ws.receive_json()
        assert gone.value.code == 4401
    good = auth_headers["Authorization"].split()[1]
    with client.websocket_connect(f"/ws/notifications?token={good}") as ws:
        assert ws.receive_json()["type"] == "hello"


# ============================================================ two businesses apart


def test_two_businesses_never_see_each_others_data(
    client: TestClient, user, catalog, auth_headers: dict
) -> None:  # noqa: ANN001
    """One installation could host a second shop later (spec Section 8); nothing may leak between them."""
    sales_a = add_member(user.business_id, "asha@shop-a.in")
    with session_scope() as s:
        lead = Lead(business_id=user.business_id, name="A's customer", contact_phone="+919811111111",
                    assigned_user_id=sales_a.user_id)  # fmt: skip
        s.add(lead)
        s.flush()
        lead_id = lead.lead_id
    client.put("/api/settings/rates", headers=auth_headers,
               json={**client.get("/api/settings/rates", headers=auth_headers).json(), "marketing": "2"})  # fmt: skip
    pid = client.get("/api/products", headers=auth_headers).json()[0]["product_id"]

    other = register_business("boss@shop-b.in", business_name="Shop B")
    b = login(client, other.email)
    assert client.get("/api/leads?view=all", headers=b).json() == []
    assert client.get("/api/products", headers=b).json() == []
    assert [m["email"] for m in client.get("/api/team", headers=b).json()] == ["boss@shop-b.in"]
    audit_b = client.get("/api/audit", headers=b).json()
    assert {e["actor"] for e in audit_b} <= {"boss@shop-b.in", "system"}  # its own sign-in and creation
    assert "owner@example.com" not in str(audit_b) and lead_id not in str(audit_b)
    assert client.get("/api/notifications", headers=b).json() == []
    assert client.get("/api/settings/rates", headers=b).json()["marketing"] != "2"
    for method, path, body in [
        ("GET", f"/api/leads/{lead_id}", None),
        ("PATCH", f"/api/leads/{lead_id}", {"status": "lost"}),
        ("POST", f"/api/leads/{lead_id}/takeover", None),
        ("POST", f"/api/leads/{lead_id}/assign", {"user_id": None}),
        ("DELETE", f"/api/leads/{lead_id}/personal-data", None),
        ("PATCH", f"/api/products/{pid}", {"price": 1}),
        ("DELETE", f"/api/products/{pid}", None),
        ("PATCH", f"/api/team/{sales_a.user_id}", {"is_active": False}),
        ("POST", f"/api/team/{sales_a.user_id}/reset-password", None),
        ("POST", f"/api/team/{sales_a.user_id}/unlock", None),
        ("GET", f"/api/performance/users/{sales_a.user_id}", None),
    ]:
        r = client.request(method, path, headers=b, json=body)
        assert r.status_code == 404, (method, path, r.status_code)
    # Shop B can't give its lead to Shop A's salesperson either.
    with session_scope() as s:
        s.add(Lead(business_id=other.business_id, name="B's customer", lead_id="LB"))
    r = client.post("/api/leads/LB/assign", json={"user_id": sales_a.user_id}, headers=b)
    assert r.status_code == 404
    with session_scope() as s:
        assert s.get(Lead, lead_id).status == LeadStatus.NEW and s.get(Lead, "LB").assigned_user_id is None


# ============================================================= at the same moment


def _admin(user) -> Principal:  # noqa: ANN001
    return Principal.for_user(
        user_id=user.user_id, business_id=user.business_id, email=user.email, role="admin"
    )


def _race(monkeypatch: pytest.MonkeyPatch, target: str | None, actions: list[Callable[[], Any]]) -> list[Any]:
    """Run `actions` in threads; each waits after `target` ("module.Class:method") until all reach it.

    With no target, the actions hold themselves (their own barrier).
    """
    results: list[Any] = [None] * len(actions)
    if target is not None:
        _hold_after(monkeypatch, target, len(actions))

    def run(i: int, fn: Callable[[], Any]) -> None:
        try:
            results[i] = fn()
        except Exception as exc:  # noqa: BLE001 - the result is what we check
            results[i] = exc

    threads = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(actions)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    return results


def _hold_after(monkeypatch: pytest.MonkeyPatch, target: str, parties: int) -> None:
    barrier = threading.Barrier(parties, timeout=10)
    module, name = target.rsplit(".", 1)
    import importlib

    owner_name, _, attr = name.partition(":")
    mod = importlib.import_module(module)
    holder = getattr(mod, owner_name) if attr else mod
    real = getattr(holder, attr or name)

    def waiting(*a: Any, **k: Any) -> Any:  # noqa: ANN401
        out = real(*a, **k)
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass
        return out

    monkeypatch.setattr(holder, attr or name, staticmethod(waiting) if attr and isinstance(
        holder.__dict__.get(attr), staticmethod) else waiting)  # fmt: skip


def _assign(admin: Principal, lead_id: str, to: str) -> str:
    from app.services.assignment import AssignmentService

    with session_scope() as s:
        AssignmentService(s, admin).assign(lead_id, to)
    return "ok"


def test_two_admins_give_the_same_lead_at_once(user, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    boss2 = add_member(user.business_id, "meera@example.com", role="admin")
    ravi = add_member(user.business_id, "ravi@example.com")
    asha = add_member(user.business_id, "asha@example.com")
    with session_scope() as s:
        s.add(Lead(business_id=user.business_id, name="Kiran", lead_id="L1"))
    results = _race(
        monkeypatch,
        "app.services.assignment.CapacityRule:check",
        [
            lambda: _assign(_admin(user), "L1", ravi.user_id),
            lambda: _assign(_admin(boss2), "L1", asha.user_id),
        ],
    )
    assert sorted(type(r).__name__ if isinstance(r, Exception) else r for r in results) == [
        "Conflict",
        "ok",
    ], results
    with session_scope() as s:
        history = s.scalars(select(LeadAssignment).where(LeadAssignment.lead_id == "L1")).all()
        owner = s.get(Lead, "L1").assigned_user_id
    assert len(history) == 1 and history[0].to_user_id == owner  # the history matches the lead


def test_simultaneous_assignments_never_exceed_the_limit(user, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    boss2 = add_member(user.business_id, "meera@example.com", role="admin")
    ravi = add_member(user.business_id, "ravi@example.com")
    with session_scope() as s:
        s.get(User, ravi.user_id).max_open_leads = 1
        s.add_all([Lead(business_id=user.business_id, name=n, lead_id=n) for n in ("L1", "L2")])
    results = _race(
        monkeypatch,
        "app.services.assignment.CapacityRule:check",
        [
            lambda: _assign(_admin(user), "L1", ravi.user_id),
            lambda: _assign(_admin(boss2), "L2", ravi.user_id),
        ],
    )
    assert sorted(type(r).__name__ if isinstance(r, Exception) else r for r in results) == [
        "Conflict",
        "ok",
    ], results
    with session_scope() as s:
        assert (
            s.scalar(select(func.count()).select_from(Lead).where(Lead.assigned_user_id == ravi.user_id)) == 1
        )


def test_two_people_mark_the_same_sale_at_once(
    client: TestClient,
    user,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    """A sale is credited once, and neither person sees a server error."""
    ravi = add_member(user.business_id, "ravi@example.com")
    boss2 = add_member(user.business_id, "meera@example.com", role="admin")
    with session_scope() as s:
        ensure_referral_code(s, s.get(User, ravi.user_id))
        s.add(Lead(business_id=user.business_id, name="Kiran", lead_id="L1", status="hot",
                   assigned_user_id=ravi.user_id))  # fmt: skip
    from app.leads import service as lead_service

    both_read = threading.Barrier(2, timeout=10)

    def mark(admin: Principal) -> str:
        with session_scope() as s:
            lead = s.get(Lead, "L1")
            assert lead.status == "hot"
            both_read.wait()  # each has seen "hot" before either saves
            lead_service.set_status(s, lead, LeadStatus.CONVERTED, admin)
        return "ok"

    results = _race(monkeypatch, None, [lambda: mark(_admin(user)), lambda: mark(_admin(boss2))])
    assert all(r == "ok" or isinstance(r, DomainError) for r in results), results
    with session_scope() as s:
        won = s.scalars(select(CreditEntry.points).where(CreditEntry.rule == "won")).all()
        assert won == [20]


def test_takeover_while_the_assistant_is_writing_a_reply(
    client: TestClient,
    user,
    catalog,
    sales_headers: dict,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    """The salesperson takes the chat over while the model is still thinking: the reply must not go out."""
    thinking, go_on = threading.Event(), threading.Event()

    def slow(_messages: Any, _schema: Any) -> str:  # noqa: ANN401
        thinking.set()
        go_on.wait(10)
        return (
            '{"reply": "Our air fryer is great!", "language": "en", "needs_human": false, "product_skus": []}'
        )

    llm = FakeLLMClient(responder=slow)
    monkeypatch.setattr("app.agents.responder.get_llm_client", lambda: llm)
    signed_post(client, "/webhooks/whatsapp", p.whatsapp_text("919800000123", "Hi, air fryer price?"))
    worker = threading.Thread(target=run_once)
    worker.start()
    assert thinking.wait(10)
    with session_scope() as s:
        lead_id = s.scalar(select(Lead.lead_id).where(Lead.contact_phone == "+919800000123"))
    # (an admin here: the lead has no owner yet, and admins may take over any conversation)
    r = client.post(f"/api/leads/{lead_id}/takeover", headers=login(client, user.email))
    assert r.status_code == 200
    go_on.set()
    worker.join(20)
    with session_scope() as s:
        agent_replies = s.scalars(
            select(Message.text).where(Message.lead_id == lead_id, Message.sender == "agent")
        ).all()
        assert s.get(Lead, lead_id).is_human_takeover
    assert agent_replies == [], agent_replies


def test_a_failure_after_the_checkpoint_is_retried_without_doubling_anything(
    client: TestClient,
    user,
    catalog,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    """The customer's message was saved before the model ran; the retry reuses it (D-055)."""
    from app.agents import engage

    real = engage.process_message
    calls = {"n": 0}

    def flaky(*a: Any, **k: Any) -> Any:  # noqa: ANN401
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("disk hiccup after the model answered")
        return real(*a, **k)

    monkeypatch.setattr(engage, "process_message", flaky)
    signed_post(client, "/webhooks/whatsapp", p.whatsapp_text("919800000456", "6 litre air fryer price?"))
    assert run_once()["event_retry"] == 1
    with session_scope() as s:
        from app.db.models import InboundEvent

        s.execute(InboundEvent.__table__.update().values(next_attempt_at=InboundEvent.received_at))
    counts = run_once()
    assert counts["event_processed"] == 1 and counts["message_sent"] == 1
    with session_scope() as s:
        lead_id = s.scalar(select(Lead.lead_id).where(Lead.contact_phone == "+919800000456"))
        directions = s.scalars(select(Message.direction).where(Message.lead_id == lead_id)).all()
    assert sorted(directions) == ["inbound", "outbound"]  # one message each way, not two


def test_an_automatic_reply_is_not_sent_after_a_person_took_over(user) -> None:  # noqa: ANN001
    from app.db.enums import Sender
    from app.leads import service as lead_service
    from app.messaging.outbox import deliver_pending
    from app.messaging.send_gate import OutboundContent, queue_message

    with session_scope() as s:
        lead = Lead(business_id=user.business_id, name="Kiran", contact_phone="+919800000789")
        s.add(lead)
        s.flush()
        lead.service_window_expires_at = lead.created_at.replace(year=2099)
        queue_message(s, lead, OutboundContent(text="Assistant reply"), idempotency_key="a1")
        lead_id = lead.lead_id
    with session_scope() as s:
        lead_service.take_over(s, s.get(Lead, lead_id), _admin(user))
    assert deliver_pending() == {"cancelled": 1}
    with session_scope() as s:
        m = s.scalar(select(Message).where(Message.idempotency_key == "a1"))
        assert m.delivery_status == "failed" and "a person took over" in m.error
        # The assistant's own hand-off message still goes out (it set the takeover itself).
        queue_message(s, s.get(Lead, lead_id), OutboundContent(text="A team member will reply."),
                      idempotency_key="a2", sender=Sender.SYSTEM)  # fmt: skip
    assert deliver_pending() == {"sent": 1}


def test_a_busy_database_is_a_polite_try_again(client: TestClient, auth_headers: dict, monkeypatch) -> None:  # noqa: ANN001
    from sqlalchemy.exc import OperationalError

    def locked(*a: Any, **k: Any) -> Any:  # noqa: ANN401
        raise OperationalError("UPDATE ...", {}, Exception("database is locked"))

    monkeypatch.setattr("app.services.audit.AuditService.latest", locked)
    r = client.get("/api/audit", headers=auth_headers)
    assert r.status_code == 503 and r.headers["Retry-After"] == "2" and "try again" in r.json()["detail"]
