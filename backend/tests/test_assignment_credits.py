"""Week 8: lead ownership, assignment, referral links, credits, performance (D-045 - D-047)."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.config import get_settings
from app.db.models import (
    AuditEvent,
    CreditEntry,
    Lead,
    LeadAssignment,
    Notification,
    User,
)
from app.db.session import session_scope
from app.dev import payloads as p
from app.domain.assignment import Assignee, AssignmentConfig, LeastLoaded, working_clock_start
from app.domain.credits import POLICY, LeadQualified, LeadWon, OwnerFirstReply, Rule
from app.domain.referral import find_code, prefilled_message, strip_code, whatsapp_link
from app.worker.processor import run_once
from tests.conftest import add_member, login, signed_post

IST = ZoneInfo("Asia/Kolkata")
HOT_TEXT = "Need 2 of the 6L air fryer, delivery Chennai this week, budget 15000. Want to order"


def _lead(**where: str) -> Lead:
    with session_scope() as s:
        q = select(Lead)
        for k, v in where.items():
            q = q.where(getattr(Lead, k) == v)
        return s.scalar(q)


def _credits(user_id: str | None = None) -> list[tuple[str, int]]:
    with session_scope() as s:
        q = select(CreditEntry).order_by(CreditEntry.created_at)
        if user_id:
            q = q.where(CreditEntry.user_id == user_id)
        return [(e.rule, e.points) for e in s.scalars(q)]


def _code(user_id: str) -> str:
    with session_scope() as s:
        return s.get(User, user_id).referral_code


def _wa(client: TestClient, phone: str, text: str, later: int = 0) -> None:
    signed_post(client, "/webhooks/whatsapp", p.whatsapp_text(phone, text, at=int(time.time()) + later))
    run_once()


@pytest.fixture
def second(user):  # noqa: ANN001, ANN201
    """Another salesperson (with a referral code, as the Team page would give them)."""
    from app.services.team import ensure_referral_code

    member = add_member(user.business_id, "priya@example.com")
    with session_scope() as s:
        ensure_referral_code(s, s.get(User, member.user_id))
    return member


@pytest.fixture
def ravi(salesperson):  # noqa: ANN001, ANN201
    from app.services.team import ensure_referral_code

    with session_scope() as s:
        ensure_referral_code(s, s.get(User, salesperson.user_id))
    return salesperson


def _assign(client: TestClient, headers: dict, lead_id: str, user_id: str | None, note: str = ""):  # noqa: ANN202
    return client.post(
        f"/api/leads/{lead_id}/assign", json={"user_id": user_id, "note": note}, headers=headers
    )


# ================================================================ the rules on their own


def test_credit_rules() -> None:
    q = POLICY.evaluate(LeadQualified("L1", "Asha", "u1"))
    assert [(a.user_id, a.rule, a.points) for a in q] == [("u1", Rule.SOURCED_QUALIFIED, 10)]
    assert POLICY.evaluate(LeadQualified("L1", "Asha", None)) == []  # not from anyone's link

    t0 = datetime(2026, 12, 3, 5, 0, tzinfo=UTC)
    for minutes, expected in ((0, [(Rule.REPLY_WITHIN_5_MIN, 3)]), (5, [(Rule.REPLY_WITHIN_5_MIN, 3)]),
                              (6, [(Rule.REPLY_WITHIN_60_MIN, 1)]), (60, [(Rule.REPLY_WITHIN_60_MIN, 1)]),
                              (61, []), (-30, [(Rule.REPLY_WITHIN_5_MIN, 3)])):  # fmt: skip
        got = POLICY.evaluate(OwnerFirstReply("L1", "Asha", "u1", t0, t0 + timedelta(minutes=minutes)))
        assert [(a.rule, a.points) for a in got] == expected, minutes

    def sale(owner: str | None, origin: str | None) -> list[tuple[str, str, int]]:
        return [
            (a.user_id, a.rule, a.points) for a in POLICY.evaluate(LeadWon("L1", "Asha", owner, origin, 0))
        ]

    assert sale("u1", None) == [("u1", Rule.WON, 20)]  # an assigned lead
    assert sale("u1", "u1") == [("u1", Rule.WON, 20), ("u1", Rule.WON_OWN_LEAD_BONUS, 4)]  # own link
    assert sale("u2", "u1") == [("u2", Rule.WON, 15), ("u1", Rule.WON_ORIGINATOR_ASSIST, 5)]  # 75/25
    assert sale(None, "u1") == []  # sold while unassigned: nobody earned it
    keys = {a.key for a in POLICY.evaluate(LeadWon("L1", "A", "u1", "u1", 0))}
    assert keys.isdisjoint({a.key for a in POLICY.evaluate(LeadWon("L1", "A", "u1", "u1", 1))})  # new cycle

    now = datetime(2026, 12, 3, tzinfo=UTC)
    assert POLICY.reversible(Rule.WON, now - timedelta(days=30), now)
    assert not POLICY.reversible(Rule.WON, now - timedelta(days=31), now)
    assert not POLICY.reversible(Rule.SOURCED_QUALIFIED, now, now)  # only sales are reversed


def test_referral_codes() -> None:
    assert find_code("Hi! I'd like to know more about your products. (Ref: K7MQ2X)") == "K7MQ2X"
    assert find_code("hello ref k7mq2x") == "K7MQ2X"
    assert find_code("I want a refund please") is None
    assert find_code("reference 123456") is None  # 1 is never in a code
    assert strip_code("Do you have kettles? (Ref: K7MQ2X)") == "Do you have kettles?"
    assert strip_code("(Ref: K7MQ2X)") == "(Ref: K7MQ2X)"  # nothing else: keep it
    link = whatsapp_link("+91 98765 43210", "K7MQ2X")
    assert link.startswith("https://wa.me/919876543210?text=Hi%21") and link.endswith("%28Ref%3A%20K7MQ2X%29")
    assert prefilled_message("K7MQ2X").endswith("(Ref: K7MQ2X)")


def test_working_hours_clock_and_suggestion() -> None:
    config = AssignmentConfig()  # 10:00-19:00
    night = datetime(2026, 12, 3, 23, 0, tzinfo=IST)
    assert working_clock_start(night, config, IST) == datetime(2026, 12, 4, 10, 0, tzinfo=IST)
    early = datetime(2026, 12, 3, 7, 30, tzinfo=IST)
    assert working_clock_start(early, config, IST) == datetime(2026, 12, 3, 10, 0, tzinfo=IST)
    noon = datetime(2026, 12, 3, 12, 0, tzinfo=IST)
    assert working_clock_start(noon, config, IST) == noon
    people = [
        Assignee("a", "Ravi", "r@x", 4, 15),
        Assignee("b", "Priya", "p@x", 2, 5),
        Assignee("c", "Full", "f@x", 5, 5),
    ]
    assert LeastLoaded().suggest(people).user_id == "a"  # 11 left beats 3 left
    assert LeastLoaded().suggest([people[2]]) is None


# ================================================================= the unassigned queue


def test_new_leads_wait_for_an_admin(client: TestClient, catalog, auth_headers, ravi, sales_headers) -> None:  # noqa: ANN001
    _wa(client, "919800000101", "6L air fryer price?")
    lead = _lead(contact_phone="+919800000101")
    assert lead.assigned_user_id is None and lead.source == "dm"
    assert client.get("/api/leads", headers=sales_headers).json() == []  # not theirs
    assert client.get(f"/api/leads/{lead.lead_id}", headers=sales_headers).status_code == 404
    assert client.post(f"/api/leads/{lead.lead_id}/takeover", headers=sales_headers).status_code == 404
    queue = client.get("/api/leads?view=unassigned", headers=auth_headers).json()
    assert [x["lead_id"] for x in queue] == [lead.lead_id]
    assert client.get("/api/leads/counts", headers=auth_headers).json()["unassigned"] == 1
    assert client.get("/api/leads/counts", headers=sales_headers).json()["unassigned"] == 0
    # An erased lead can't be given out, so it leaves the queue.
    assert client.delete(f"/api/leads/{lead.lead_id}/personal-data", headers=auth_headers).status_code == 200
    assert client.get("/api/leads?view=unassigned", headers=auth_headers).json() == []
    assert client.get("/api/leads/counts", headers=auth_headers).json()["unassigned"] == 0
    assert _assign(client, auth_headers, lead.lead_id, ravi.user_id).status_code == 422


def test_admin_assigns_and_it_is_logged(
    client: TestClient, catalog, user, auth_headers, ravi, sales_headers
) -> None:  # noqa: ANN001
    _wa(client, "919800000102", "6L air fryer price?")
    lead = _lead(contact_phone="+919800000102")
    menu = client.get("/api/leads-assignees", headers=auth_headers).json()
    assert [(m["email"], m["open_leads"], m["limit"], m["suggested"]) for m in menu] == [
        ("ravi@example.com", 0, 15, True)
    ]
    r = _assign(client, auth_headers, lead.lead_id, ravi.user_id, "Speaks Tamil")
    assert r.status_code == 200 and r.json()["assigned_to"] == "Ravi"
    mine = client.get("/api/leads", headers=sales_headers).json()
    assert [x["lead_id"] for x in mine] == [lead.lead_id]
    detail = client.get(f"/api/leads/{lead.lead_id}", headers=sales_headers).json()
    assert detail["assignments"][0] | {"created_at": None} == {
        "created_at": None, "reason": "manual", "from_name": None, "to_name": "Ravi",
        "by_name": "owner@example.com", "note": "Speaks Tamil",
    }  # fmt: skip
    assert any(a["kind"] == "assign" and a["detail"]["new"] == "Ravi" for a in detail["activity"])
    with session_scope() as s:
        audit = s.scalar(select(AuditEvent).where(AuditEvent.action == "lead.assigned"))
        assert (
            audit.actor == "owner@example.com"
            and audit.detail["to"] == "Ravi"
            and audit.target_id == lead.lead_id
        )
        note = s.scalar(select(Notification).where(Notification.kind == "lead_assigned"))
        assert note.status == "queued" and "Speaks Tamil" in note.body
    # Week 9: sent to the new owner only (log mode: written to the log), never to the shop address.
    from app.alerts.notify import deliver_notifications

    deliver_notifications()
    alerts = client.get("/api/notifications", headers=sales_headers).json()
    assert [a["kind"] for a in alerts] == ["lead_assigned"]
    assert alerts[0]["sent_to"] == [{"to": "Ravi", "channel": "email", "status": "logged", "error": None}]
    # Only admins assign; salespeople can't even see the menu.
    assert _assign(client, sales_headers, lead.lead_id, None).status_code == 403
    # Admins and deactivated people can't be given leads.
    assert _assign(client, auth_headers, lead.lead_id, user.user_id).status_code == 422
    # Back to the queue: the salesperson loses sight of it.
    assert _assign(client, auth_headers, lead.lead_id, None).json()["assigned_to"] is None
    assert client.get(f"/api/leads/{lead.lead_id}", headers=sales_headers).status_code == 404


def test_capacity_limit(client: TestClient, catalog, auth_headers, ravi, second) -> None:  # noqa: ANN001
    cfg = client.get("/api/settings/assignment", headers=auth_headers).json()
    assert (
        client.put(
            "/api/settings/assignment", json=cfg | {"max_open_leads": 1}, headers=auth_headers
        ).status_code
        == 200
    )
    ids = []
    for i in range(3):
        _wa(client, f"91980000020{i}", "kettle price?")
        ids.append(_lead(contact_phone=f"+91980000020{i}").lead_id)
    assert _assign(client, auth_headers, ids[0], ravi.user_id).status_code == 200
    full = _assign(client, auth_headers, ids[1], ravi.user_id)
    assert full.status_code == 409 and "already has 1 open leads (limit 1)" in full.json()["detail"]
    menu = {m["email"]: m for m in client.get("/api/leads-assignees", headers=auth_headers).json()}
    assert menu["ravi@example.com"]["has_room"] is False and menu["priya@example.com"]["suggested"] is True
    # Closing a lead makes room again.
    client.patch(f"/api/leads/{ids[0]}", json={"status": "lost"}, headers=auth_headers)
    assert _assign(client, auth_headers, ids[1], ravi.user_id).status_code == 200
    # A person's own limit overrides the business default.
    r = client.patch(f"/api/team/{ravi.user_id}", json={"max_open_leads": 2}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["max_open_leads"] == 2 and r.json()["open_leads"] == 1
    assert _assign(client, auth_headers, ids[2], ravi.user_id).status_code == 200
    with session_scope() as s:
        changed = s.scalars(select(AuditEvent.action).where(AuditEvent.action == "settings.changed")).all()
        assert changed == ["settings.changed"]


# ========================================================================= referral links


def test_own_link_makes_the_customer_yours(
    client: TestClient, catalog, ravi, sales_headers, monkeypatch
) -> None:  # noqa: ANN001
    code = _code(ravi.user_id)
    _wa(client, "919800000301", prefilled_message(code))
    lead = _lead(contact_phone="+919800000301")
    assert (lead.source, lead.assigned_user_id, lead.sourced_by_user_id) == (
        "referral",
        ravi.user_id,
        ravi.user_id,
    )
    mine = client.get("/api/leads", headers=sales_headers).json()
    assert mine[0]["sourced_by"] == "Ravi"
    with session_scope() as s:
        [hist] = s.scalars(select(LeadAssignment).where(LeadAssignment.lead_id == lead.lead_id)).all()
        assert hist.reason == "referral" and hist.assigned_by_user_id is None
        assert s.scalar(select(Notification).where(Notification.kind == "lead_assigned")) is None

    # The link and QR code on the salesperson's page.
    off = client.get("/api/performance/me/referral", headers=sales_headers).json()
    assert off["code"] == code and off["link"] is None and "WHATSAPP_DISPLAY_NUMBER" in off["note"]
    assert client.get("/api/performance/me/referral/qr.svg", headers=sales_headers).status_code == 404
    monkeypatch.setenv("WHATSAPP_DISPLAY_NUMBER", "919876543210")
    get_settings.cache_clear()
    on = client.get("/api/performance/me/referral", headers=sales_headers).json()
    assert on["link"] == whatsapp_link("919876543210", code)
    qr = client.get("/api/performance/me/referral/qr.svg", headers=sales_headers)
    assert qr.status_code == 200 and qr.headers["content-type"] == "image/svg+xml" and b"<svg" in qr.content


def test_links_cannot_claim_existing_customers_or_be_faked(
    client: TestClient, catalog, auth_headers, ravi, second
) -> None:  # noqa: ANN001
    _wa(client, "919800000401", "kettle price?")  # already a customer
    _wa(client, "919800000401", prefilled_message(_code(ravi.user_id)), later=5)
    assert _lead(contact_phone="+919800000401").assigned_user_id is None  # source locked at first touch

    _wa(client, "919800000402", "Hi (Ref: ZZZZZZ)")  # no such code
    assert _lead(contact_phone="+919800000402").assigned_user_id is None

    old = _code(second.user_id)
    r = client.post(f"/api/team/{second.user_id}/referral-code", headers=auth_headers)
    assert r.status_code == 200 and r.json()["referral_code"] not in (None, old)
    _wa(client, "919800000403", prefilled_message(old))  # a rotated code stops working
    assert _lead(contact_phone="+919800000403").assigned_user_id is None

    client.patch(f"/api/team/{ravi.user_id}", json={"is_active": False}, headers=auth_headers)
    _wa(client, "919800000404", prefilled_message(_code(ravi.user_id)))  # deactivated: ignored
    assert _lead(contact_phone="+919800000404").assigned_user_id is None
    with session_scope() as s:
        assert (
            s.scalar(select(AuditEvent).where(AuditEvent.action == "team.referral_code_rotated")).detail[
                "old"
            ]
            == old
        )


# ============================================================================== credits


def test_own_lead_from_link_to_sale_earns_37(client: TestClient, catalog, ravi, sales_headers) -> None:  # noqa: ANN001
    phone = "919800000501"
    _wa(client, phone, prefilled_message(_code(ravi.user_id)))
    _wa(client, phone, HOT_TEXT, later=5)
    lead = _lead(contact_phone="+" + phone)
    assert lead.status == "hot"
    assert _credits(ravi.user_id) == [(Rule.SOURCED_QUALIFIED, 10)]
    _wa(client, phone, "and one more question", later=10)  # qualifying again earns nothing more
    assert _credits(ravi.user_id) == [(Rule.SOURCED_QUALIFIED, 10)]

    sent = client.post(
        f"/api/leads/{lead.lead_id}/message", json={"text": "Hi, Ravi here!"}, headers=sales_headers
    )
    assert sent.json()["decision"] == "queued"
    client.post(f"/api/leads/{lead.lead_id}/message", json={"text": "Shall I book?"}, headers=sales_headers)
    client.patch(f"/api/leads/{lead.lead_id}", json={"status": "converted"}, headers=sales_headers)
    assert _credits(ravi.user_id) == [
        (Rule.SOURCED_QUALIFIED, 10), (Rule.REPLY_WITHIN_5_MIN, 3), (Rule.WON, 20), (Rule.WON_OWN_LEAD_BONUS, 4),
    ]  # fmt: skip

    page = client.get("/api/performance/me", headers=sales_headers).json()
    me = page["person"]
    assert (me["credits"], me["credits_all_time"], me["rank"], page["ranked_among"]) == (37, 37, 1, 1)
    assert (me["received"], me["received_from_own_link"], me["own_link_qualified"]) == (1, 1, 1)
    assert (me["won"], me["lost"], me["win_rate_pct"]) == (1, 0, 100.0)
    assert me["reply"]["replied"] == 1 and me["reply"]["within_5_min_pct"] == 100.0
    assert [line["points"] for line in page["statement"]] == [4, 20, 3, 10]  # newest first
    lead_view = client.get(f"/api/leads/{lead.lead_id}", headers=sales_headers).json()
    assert sum(c["points"] for c in lead_view["credits"]) == 37


def test_reassigned_lead_splits_the_sale(client: TestClient, catalog, auth_headers, ravi, second) -> None:  # noqa: ANN001
    phone = "919800000601"
    _wa(client, phone, prefilled_message(_code(ravi.user_id)))
    lead = _lead(contact_phone="+" + phone)
    assert _assign(client, auth_headers, lead.lead_id, second.user_id, "Ravi on leave").status_code == 200
    assert _lead(lead_id=lead.lead_id).sourced_by_user_id == ravi.user_id  # the source never moves
    priya = login(client, second.email)
    client.patch(f"/api/leads/{lead.lead_id}", json={"status": "converted"}, headers=priya)
    assert _credits(second.user_id) == [(Rule.WON, 15)]
    assert _credits(ravi.user_id) == [(Rule.WON_ORIGINATOR_ASSIST, 5)]


def test_undoing_a_sale_reverses_it_within_30_days_only(
    client: TestClient, catalog, auth_headers, ravi
) -> None:  # noqa: ANN001
    _wa(client, "919800000701", "kettle price?")
    lead = _lead(contact_phone="+919800000701")
    _assign(client, auth_headers, lead.lead_id, ravi.user_id)
    client.patch(f"/api/leads/{lead.lead_id}", json={"status": "converted"}, headers=auth_headers)
    client.patch(f"/api/leads/{lead.lead_id}", json={"status": "lost"}, headers=auth_headers)
    assert _credits(ravi.user_id) == [(Rule.WON, 20), (Rule.REVERSAL, -20)]
    client.patch(
        f"/api/leads/{lead.lead_id}", json={"status": "converted"}, headers=auth_headers
    )  # sold after all
    client.patch(
        f"/api/leads/{lead.lead_id}", json={"status": "converted"}, headers=auth_headers
    )  # repeat: no-op
    assert sum(pts for _, pts in _credits(ravi.user_id)) == 20
    with session_scope() as s:  # 31 days later the sale stands
        s.execute(update(CreditEntry).values(created_at=datetime.now(UTC) - timedelta(days=31)))
    client.patch(f"/api/leads/{lead.lead_id}", json={"status": "contacted"}, headers=auth_headers)
    assert sum(pts for _, pts in _credits(ravi.user_id)) == 20
    with session_scope() as s:
        rev = s.scalar(select(CreditEntry).where(CreditEntry.rule == Rule.REVERSAL))
        assert rev.reverses_entry_id is not None and rev.reason.startswith("Sale undone")


def test_nobody_can_hand_out_points(client: TestClient, catalog, auth_headers, ravi, sales_headers) -> None:  # noqa: ANN001
    """No route writes credits; a manual "hot" earns no qualified credit; admins earn none."""
    for path, ops in client.get("/openapi.json").json()["paths"].items():
        if "credit" in path or path.startswith("/api/performance"):
            assert set(ops) == {"get"}, path
    phone = "919800000801"
    _wa(client, phone, prefilled_message(_code(ravi.user_id)))
    lead = _lead(contact_phone="+" + phone)
    client.patch(f"/api/leads/{lead.lead_id}", json={"status": "hot"}, headers=sales_headers)
    assert _credits() == []
    # A sale on an unassigned lead, or one owned by nobody, earns nothing for anyone.
    _wa(client, "919800000802", "kettle price?")
    other = _lead(contact_phone="+919800000802")
    client.patch(f"/api/leads/{other.lead_id}", json={"status": "converted"}, headers=auth_headers)
    assert _credits() == []
    assert client.get("/api/performance/me", headers=auth_headers).status_code == 422  # admins: no credits
    # A salesperson made admin keeps their closed leads, but a later sale on one earns nothing.
    _assign(client, auth_headers, other.lead_id, ravi.user_id)
    client.patch(f"/api/leads/{other.lead_id}", json={"status": "lost"}, headers=auth_headers)
    client.patch(f"/api/team/{ravi.user_id}", json={"role": "admin"}, headers=auth_headers)
    assert _lead(lead_id=other.lead_id).assigned_user_id == ravi.user_id
    client.patch(f"/api/leads/{other.lead_id}", json={"status": "converted"}, headers=auth_headers)
    assert _credits() == []


def test_fast_reply_credit_once_per_lead_and_person(
    client: TestClient, catalog, auth_headers, ravi, second, sales_headers
) -> None:  # noqa: ANN001
    # Working hours all day, so each assignment starts its own clock whatever time the test runs.
    cfg = client.get("/api/settings/assignment", headers=auth_headers).json()
    client.put(
        "/api/settings/assignment",
        json=cfg | {"work_from_hour": 0, "work_until_hour": 24},
        headers=auth_headers,
    )
    _wa(client, "919800000901", "kettle price?")
    lead = _lead(contact_phone="+919800000901")
    _assign(client, auth_headers, lead.lead_id, ravi.user_id)
    client.post(f"/api/leads/{lead.lead_id}/message", json={"text": "Hello!"}, headers=sales_headers)
    _assign(client, auth_headers, lead.lead_id, second.user_id)
    _assign(client, auth_headers, lead.lead_id, ravi.user_id)  # back and forth
    client.post(f"/api/leads/{lead.lead_id}/message", json={"text": "Me again"}, headers=sales_headers)
    assert [r for r, _ in _credits(ravi.user_id)] == [Rule.REPLY_WITHIN_5_MIN]
    # Admins replying earn nothing either.
    client.post(f"/api/leads/{lead.lead_id}/message", json={"text": "Admin here"}, headers=auth_headers)
    assert len(_credits()) == 1


def test_night_assignment_starts_the_clock_at_working_hours(user, ravi) -> None:  # noqa: ANN001
    from app.services.credits import CreditService

    with session_scope() as s:
        lead = Lead(business_id=user.business_id, name="Asha", assigned_user_id=ravi.user_id)
        s.add(lead)
        s.flush()
        night = datetime(2026, 12, 3, 23, 0, tzinfo=IST)
        s.add(LeadAssignment(business_id=user.business_id, lead_id=lead.lead_id, to_user_id=ravi.user_id,
                             reason="manual", note="", created_at=night))  # fmt: skip
        s.flush()
        made = CreditService(s, user.business_id).owner_replied(
            lead, ravi.user_id, at=datetime(2026, 12, 4, 10, 4, tzinfo=IST)
        )
        assert [(e.rule, e.points) for e in made] == [(Rule.REPLY_WITHIN_5_MIN, 3)]


def test_owners_carried_over_from_week_7_are_not_timed(
    client: TestClient, user, ravi, auth_headers, sales_headers
) -> None:  # noqa: ANN001
    """An owner set by the upgrade: when they got the lead, and whether they replied, is unknown (D-048)."""
    from app.services.credits import CreditService

    with session_scope() as s:
        lead = Lead(business_id=user.business_id, name="Old", assigned_user_id=ravi.user_id)
        s.add(lead)
        s.flush()
        s.add(LeadAssignment(business_id=user.business_id, lead_id=lead.lead_id, to_user_id=ravi.user_id,
                             reason="migrated", note="", created_at=datetime.now(UTC) - timedelta(minutes=2)))  # fmt: skip
        s.flush()
        assert CreditService(s, user.business_id).owner_replied(lead, ravi.user_id) == []
        lead_id = lead.lead_id
    me = client.get("/api/performance/me", headers=sales_headers).json()["person"]
    assert me["received"] == 0 and me["reply"]["waiting"] == 0
    # Given again by an admin later: that one counts as usual.
    _assign(client, auth_headers, lead_id, None)
    _assign(client, auth_headers, lead_id, ravi.user_id)
    me = client.get("/api/performance/me", headers=sales_headers).json()["person"]
    assert me["received"] == 1 and me["reply"]["waiting"] == 1


# =================================================================== deactivation, alerts


def test_deactivating_returns_open_leads_but_keeps_credits(
    client: TestClient, catalog, auth_headers, ravi
) -> None:  # noqa: ANN001
    ids = []
    for i in range(2):
        _wa(client, f"91980000100{i}", "kettle price?")
        ids.append(_lead(contact_phone=f"+91980000100{i}").lead_id)
        _assign(client, auth_headers, ids[-1], ravi.user_id)
    client.patch(f"/api/leads/{ids[0]}", json={"status": "converted"}, headers=auth_headers)
    r = client.patch(f"/api/team/{ravi.user_id}", json={"is_active": False}, headers=auth_headers)
    assert r.status_code == 200
    assert _lead(lead_id=ids[0]).assigned_user_id == ravi.user_id  # a closed sale stays theirs
    assert _lead(lead_id=ids[1]).assigned_user_id is None  # the open one goes back to the queue
    assert _credits(ravi.user_id) == [(Rule.WON, 20)]
    with session_scope() as s:
        reasons = s.scalars(select(LeadAssignment.reason).where(LeadAssignment.lead_id == ids[1])).all()
        assert reasons == ["manual", "owner_deactivated"]
        audit = s.scalar(select(AuditEvent).where(AuditEvent.action == "team.user_deactivated"))
        assert audit.detail["leads_returned_to_queue"] == 1


def test_alerts_are_per_person(client: TestClient, catalog, auth_headers, ravi, sales_headers) -> None:  # noqa: ANN001
    _wa(client, "919800001101", HOT_TEXT)  # hot -> an alert, while unassigned
    lead = _lead(contact_phone="+919800001101")
    assert client.get("/api/notifications/unread-count", headers=sales_headers).json()["unread"] == 0
    _assign(client, auth_headers, lead.lead_id, ravi.user_id)
    assert (
        client.get("/api/notifications/unread-count", headers=sales_headers).json()["unread"] == 2
    )  # hot + given
    client.post(
        "/api/notifications/read", json={"lead_id": lead.lead_id}, headers=auth_headers
    )  # admin reads
    assert client.get("/api/notifications/unread-count", headers=auth_headers).json()["unread"] == 0
    assert (
        client.get("/api/notifications/unread-count", headers=sales_headers).json()["unread"] == 2
    )  # still unread
    client.post("/api/notifications/read", json={"all": True}, headers=sales_headers)
    assert client.get("/api/notifications/unread-count", headers=sales_headers).json()["unread"] == 0


def test_live_updates_only_show_your_leads(client: TestClient, catalog, auth_headers, ravi) -> None:  # noqa: ANN001
    from app.api.ws import _changes
    from app.services.auth import principal_of

    _wa(client, "919800001201", HOT_TEXT)
    lead = _lead(contact_phone="+919800001201")
    with session_scope() as s:
        me = principal_of(s.get(User, ravi.user_id))
    since = datetime.now(UTC) - timedelta(minutes=5)
    assert _changes(me, since) == ([], [])
    _assign(client, auth_headers, lead.lead_id, ravi.user_id)
    notes, leads = _changes(me, since)
    assert {n["kind"] for n in notes} == {"hot_lead", "lead_assigned"} and [lid for lid, _ in leads] == [
        lead.lead_id
    ]


# =========================================================================== team results


def test_team_performance_for_admins(
    client: TestClient, catalog, auth_headers, ravi, second, sales_headers
) -> None:  # noqa: ANN001
    _wa(client, "919800001301", prefilled_message(_code(ravi.user_id)))
    own = _lead(contact_phone="+919800001301")
    client.patch(f"/api/leads/{own.lead_id}", json={"status": "converted"}, headers=sales_headers)
    _wa(client, "919800001302", "kettle price?")
    queued = _lead(contact_phone="+919800001302")
    team = client.get("/api/performance/team?days=7", headers=auth_headers).json()
    rows = {r["email"]: r for r in team["people"]}
    assert (rows["ravi@example.com"]["credits"], rows["ravi@example.com"]["rank"]) == (24, 1)
    assert (rows["priya@example.com"]["credits"], rows["priya@example.com"]["rank"]) == (0, 2)
    assert team["queue"]["unassigned_open"] == 1 and team["queue"]["oldest_waiting_minutes"] is not None
    assert team["totals"]["won"] == 1
    _assign(client, auth_headers, queued.lead_id, second.user_id)
    assert (
        client.get("/api/performance/team", headers=auth_headers).json()["queue"]["assigned_in_period"] == 1
    )
    other = client.get(f"/api/performance/users/{second.user_id}", headers=auth_headers).json()
    assert other["person"]["received_from_admin"] == 1 and other["person"]["reply"]["waiting"] == 1
    assert client.get(f"/api/performance/users/{second.user_id}", headers=sales_headers).status_code == 403
    policy = client.get("/api/credits/policy", headers=sales_headers).json()
    assert policy["version"] == 1 and policy["reversal_window_days"] == 30 and len(policy["rules"]) == 7
