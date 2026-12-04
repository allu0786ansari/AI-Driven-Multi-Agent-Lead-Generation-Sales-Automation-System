"""Week 9: typed settings, channels behind one interface, alert routing, sign-in lockout, catalog files."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.alerts import notify as notify_mod
from app.alerts.notify import deliver_notifications, notify
from app.alerts.senders import FakeAlertSender
from app.config import get_settings
from app.db.enums import Channel, NotificationKind, PricingCategory, Sender, SignInOutcome
from app.db.models import (
    AuditEvent,
    Business,
    BusinessSetting,
    Lead,
    Message,
    Notification,
    NotificationDelivery,
    Product,
    SignInAttempt,
    User,
)
from app.db.session import session_scope
from app.dev import payloads as p
from app.domain.sign_in import POLICY
from app.llm.fake import FakeLLMClient
from app.messaging import channels as channels_mod
from app.messaging.channels import Delivery, MessagingChannel, Plan, ReplyOption, channel_for
from app.messaging.send_gate import Decision, OutboundContent, queue_message
from app.services.alert_routing import AlertRouter
from app.services.business_settings import MESSAGING, RATES
from app.services.settings_registry import SETTINGS
from app.services.sign_in_guard import SignInGuard
from app.worker.processor import run_once
from tests.conftest import TEST_PASSWORD, add_member, login, signed_post

SECTIONS = [
    "business", "qualification", "assignment", "nurture", "messaging",
    "templates", "rates", "alerts", "content_products", "retention",  # Week 11
    "privacy",  # Week 13
    "baseline",  # Week 12
]  # fmt: skip


def _lead(business_id: str, **kw) -> str:  # noqa: ANN003
    with session_scope() as s:
        lead = Lead(business_id=business_id, name="Priya", contact_phone="+919876543210", **kw)
        s.add(lead)
        s.flush()
        return lead.lead_id


def _audits(action: str) -> list[AuditEvent]:
    with session_scope() as s:
        return list(
            s.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.created_at))
        )


# ============================================================ typed settings (D-049)


def test_every_section_is_listed_readable_and_admin_only(
    client: TestClient, auth_headers: dict, sales_headers: dict
) -> None:
    listed = client.get("/api/settings", headers=auth_headers).json()
    assert [s["key"] for s in listed] == SECTIONS
    assert {s["key"]: s["saved"] for s in listed}["business"] is True  # on the business row
    assert {s["key"]: s["saved"] for s in listed}["rates"] is False  # still .env
    for s in listed:
        assert client.get(s["path"], headers=auth_headers).status_code == 200
        assert client.get(s["path"], headers=sales_headers).status_code == 403
        body = client.get(s["path"], headers=auth_headers).json()
        assert client.put(s["path"], json=body, headers=sales_headers).status_code == 403
    assert client.get("/api/settings", headers=sales_headers).status_code == 403


def test_save_validates_audits_changed_fields_and_hides_nothing_else(
    client: TestClient, auth_headers: dict
) -> None:
    rates = client.get("/api/settings/rates", headers=auth_headers).json()
    assert Decimal(rates["marketing"]) == Decimal("0.8631")  # from .env until saved
    bad = client.put("/api/settings/rates", json={**rates, "marketing": -1}, headers=auth_headers)
    assert bad.status_code == 422
    ok = client.put(
        "/api/settings/rates",
        json={**rates, "marketing": "0.95", "note": "Rate card Dec"},
        headers=auth_headers,
    )
    assert ok.status_code == 200 and Decimal(ok.json()["marketing"]) == Decimal("0.95")
    [entry] = _audits("settings.changed")
    assert entry.target_id == "rates" and entry.detail["changed"] == ["marketing", "note"]
    assert entry.detail["new"]["marketing"] == "0.95" and entry.detail["old"]["note"] == ""
    # Saving the same value again changes nothing but is still recorded (who looked and saved).
    client.put("/api/settings/rates", json=ok.json(), headers=auth_headers)
    assert _audits("settings.changed")[-1].detail["changed"] == []


def test_a_stored_value_that_no_longer_validates_falls_back_to_the_default(user) -> None:  # noqa: ANN001
    with session_scope() as s:
        s.add(BusinessSetting(business_id=user.business_id, key="rates", value={"marketing": "lots"}))
    with session_scope() as s:
        assert RATES.load(s, user.business_id).marketing == Decimal("0.8631")
        # Fields added later get their defaults instead of failing.
        s.merge(BusinessSetting(business_id=user.business_id, key="messaging", value={"reply_max_words": 60}))
        s.flush()
        loaded = MESSAGING.load(s, user.business_id)
        assert loaded.reply_max_words == 60 and loaded.comment_public_reply is True


def test_business_profile_is_the_name_the_assistant_uses(
    client: TestClient,
    auth_headers: dict,
    catalog,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    llm = FakeLLMClient()
    monkeypatch.setattr("app.agents.responder.get_llm_client", lambda: llm)
    body = client.get("/api/settings/business", headers=auth_headers).json()
    assert body == {"business_name": "Test Store", "product_category": "Kitchen appliances"}
    assert (
        client.put("/api/settings/business", json={"business_name": "  "}, headers=auth_headers).status_code
        == 422
    )
    client.put(
        "/api/settings/business",
        json={"business_name": "Sharma Kitchen", "product_category": "Kitchen"},
        headers=auth_headers,
    )
    assert client.get("/api/auth/me", headers=auth_headers).json()["business_name"] == "Sharma Kitchen"
    llm.enqueue({"reply": "Hello!", "language": "en", "needs_human": False, "product_skus": []})
    signed_post(client, "/webhooks/whatsapp", p.whatsapp_text("919800000001", "air fryer price?"))
    run_once()
    system = llm.calls[0]["messages"][0].content
    assert "Sharma Kitchen" in system and "our store" not in system


def test_messaging_settings_drive_lead_forms_and_comments(
    client: TestClient,
    auth_headers: dict,
    catalog,  # noqa: ANN001
) -> None:
    messaging = client.get("/api/settings/messaging", headers=auth_headers).json()
    assert messaging["lead_form_template"] == "lead_form_welcome"  # .env default
    bad = {**messaging, "comment_public_reply": True, "comment_public_reply_text": " "}
    assert client.put("/api/settings/messaging", json=bad, headers=auth_headers).status_code == 422
    new = {
        **messaging,
        "lead_form_template": "welcome_v2",
        "comment_public_reply": False,
        "lead_form_optin_wording": "Yes, WhatsApp me about my order and offers.",
    }
    assert client.put("/api/settings/messaging", json=new, headers=auth_headers).status_code == 200

    signed_post(client, "/webhooks/meta/page", p.leadgen(leadgen_id="77771234"))
    signed_post(client, "/webhooks/meta/instagram", p.instagram_comment("price of the air fryer?"))
    run_once()
    with session_scope() as s:
        templates = s.scalars(select(Message.template_name).where(Message.template_name.is_not(None))).all()
        kinds = [
            m.payload["type"]
            for m in s.scalars(
                select(Message).where(Message.channel == "instagram", Message.direction == "outbound")
            )
        ]
        from app.db.models import ConsentEvent

        wording = s.scalar(select(ConsentEvent.wording_shown))
    assert templates == ["welcome_v2"]
    assert kinds == ["private_reply"]  # no public reply any more
    assert wording == "Yes, WhatsApp me about my order and offers."


def test_rates_price_new_messages_and_old_ones_keep_their_cost(
    user, auth_headers: dict, client: TestClient
) -> None:  # noqa: ANN001
    lead_id = _lead(user.business_id, whatsapp_opt_in=True)

    def send(key: str) -> Decimal:
        with session_scope() as s:
            r = queue_message(
                s, s.get(Lead, lead_id), OutboundContent(template_name="nurture_offer"),
                idempotency_key=key, sender=Sender.NURTURE,
            )  # fmt: skip
            return r.message.estimated_cost

    assert send("a") == Decimal("0.8631")
    rates = client.get("/api/settings/rates", headers=auth_headers).json()
    client.put("/api/settings/rates", json={**rates, "marketing": "1.10"}, headers=auth_headers)
    assert send("b") == Decimal("1.1000")
    with session_scope() as s:
        costs = sorted(m.estimated_cost for m in s.scalars(select(Message)))
        assert costs == [Decimal("0.8631"), Decimal("1.1000")]
        assert s.get(Lead, lead_id).messaging_cost_estimate == Decimal("1.9631")


def test_templates_say_where_they_are_used_and_what_would_fail(
    client: TestClient, auth_headers: dict
) -> None:
    body = client.get("/api/templates", headers=auth_headers).json()
    assert body["source"] == "settings" and body["problems"] == []
    by_name = {t["name"]: t for t in body["templates"]}
    assert by_name["lead_form_welcome"]["used_for"] == ["Lead form welcome"]
    assert by_name["nurture_offer"]["used_for"] == ["Follow-up 2 (after 5 days)"]

    tl = client.get("/api/settings/templates", headers=auth_headers).json()
    tl["templates"] = [t for t in tl["templates"] if t["name"] != "nurture_last_check"]
    tl["templates"][0]["body"] = "Hi {{1}}!"  # the welcome now has one value, the form sends two
    assert client.put("/api/settings/templates", json=tl, headers=auth_headers).status_code == 200
    problems = client.get("/api/templates", headers=auth_headers).json()["problems"]
    assert problems == [
        'Lead form welcome sends 2 value(s) but "lead_form_welcome" has 1: WhatsApp will refuse it.',
        'Follow-up 3 (after 10 days) uses "nurture_last_check", which is not in the template list.',
    ]
    gaps = {**tl, "templates": [{"name": "x_y", "body": "Hi {{2}}"}]}
    assert client.put("/api/settings/templates", json=gaps, headers=auth_headers).status_code == 422
    twice = {**tl, "templates": [{"name": "a", "body": "A"}, {"name": "a", "body": "B"}]}
    assert client.put("/api/settings/templates", json=twice, headers=auth_headers).status_code == 422


def test_templates_from_meta_flag_unapproved_ones(
    client: TestClient, auth_headers: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api import templates as tmod

    s = get_settings()
    for k, v in {
        "meta_api_mode": "live",
        "whatsapp_business_account_id": "W",
        "whatsapp_access_token": "T",
    }.items():
        monkeypatch.setattr(s, k, v)
    meta = [
        ("lead_form_welcome", "APPROVED", "Hi {{1}}, about {{2}}"),
        ("nurture_followup_1", "PENDING", "Hi {{1}}, {{2}}?"),
        ("nurture_offer", "APPROVED", "{{1}} {{2}} {{3}}"),
        ("nurture_last_check", "REJECTED", "{{1}} {{2}}"),
    ]
    monkeypatch.setattr(
        tmod,
        "request",
        lambda *a, **k: {
            "data": [
                {"name": n, "status": st, "language": "en", "components": [{"type": "BODY", "text": b}]}
                for n, st, b in meta
            ]
        },
    )
    body = client.get("/api/templates", headers=auth_headers).json()
    assert body["source"] == "meta"
    assert body["problems"] == [
        'Follow-up 1 (after 2 days) uses "nurture_followup_1", which Meta has not approved (PENDING).',
        'Follow-up 3 (after 10 days) uses "nurture_last_check", which Meta has not approved (REJECTED).',
    ]


# ============================================================ channels (D-051)


def test_each_channel_answers_for_its_own_rules(user) -> None:  # noqa: ANN001
    assert {c for c in channels_mod.CHANNELS} == {"whatsapp", "instagram", "messenger"}
    assert channel_for("sms") is None
    lead_id = _lead(user.business_id, instagram_scoped_id="IG1")
    now = datetime.now(UTC)
    with session_scope() as s:
        lead = s.get(Lead, lead_id)
        wa = channel_for(Channel.WHATSAPP).plan(s, lead, OutboundContent(text="hi"), now)
        ig = channel_for(Channel.INSTAGRAM).plan(s, lead, OutboundContent(template_name="t"), now)
        assert (wa.decision, wa.reason) == (Decision.NEEDS_TEMPLATE, "24-hour service window is closed")
        assert (ig.decision, ig.reason) == (Decision.BLOCKED, "templates are not available on instagram")
        r = queue_message(s, lead, OutboundContent(text="hi"), idempotency_key="k", channel="sms")
        assert (r.decision, r.reason) == (Decision.BLOCKED, "channel sms not supported")
        from app.leads.service import reply_options

        assert [(o.channel, o.label) for o in reply_options(s, lead)] == [
            ("whatsapp", "WhatsApp"),
            ("instagram", "Instagram"),
        ]


def test_a_new_channel_plugs_in_without_touching_the_gate_or_outbox(
    user,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    """The point of the interface: a channel is a class, registered once."""
    delivered: list[str] = []

    class SmsChannel(MessagingChannel):
        channel = "sms"  # type: ignore[assignment]
        label = "SMS"

        def reachable(self, lead: Lead) -> bool:
            return bool(lead.contact_phone)

        def plan(self, session, lead, content, now) -> Plan:  # noqa: ANN001
            return Plan({"type": "text"}, PricingCategory.SERVICE, Decimal("0.25"), content.text)

        def deliver(self, message, lead) -> Delivery:  # noqa: ANN001
            delivered.append(message.text)
            return Delivery("sms-1")

        def reply_option(self, session, lead, now, opted_out) -> ReplyOption:  # noqa: ANN001
            return ReplyOption("sms", True, False, None, "", self.label)

    monkeypatch.setitem(channels_mod.CHANNELS, "sms", SmsChannel())
    lead_id = _lead(user.business_id)
    with session_scope() as s:
        r = queue_message(s, s.get(Lead, lead_id), OutboundContent(text="Your order shipped"), idempotency_key="s1",
                          channel="sms", sender=Sender.SALESPERSON)  # fmt: skip
        assert r.decision == Decision.QUEUED and r.message.estimated_cost == Decimal("0.25")
    assert run_once()["message_sent"] == 1 and delivered == ["Your order shipped"]
    with session_scope() as s:
        assert s.scalar(select(Message.platform_message_id)) == "sms-1"


def test_a_message_on_a_channel_that_left_fails_visibly(user) -> None:  # noqa: ANN001
    lead_id = _lead(user.business_id)
    with session_scope() as s:
        s.add(Message(business_id=user.business_id, lead_id=lead_id, channel="fax", direction="outbound",
                      sender="salesperson", text="?", delivery_status="queued", idempotency_key="fax1",
                      payload={"type": "text"}, next_attempt_at=datetime.now(UTC)))  # fmt: skip
    run_once()
    with session_scope() as s:
        m = s.scalar(select(Message).where(Message.idempotency_key == "fax1"))
        assert m.delivery_status == "failed" and "no sender for channel fax" in m.error


# ============================================================ alert routing (D-050)


@pytest.fixture
def team(user):  # noqa: ANN001, ANN201
    """An admin (the owner), a second admin, two salespeople."""
    boss = add_member(user.business_id, "meera@example.com", role="admin")
    ravi = add_member(user.business_id, "ravi@example.com")
    asha = add_member(user.business_id, "asha@example.com")
    return {"owner": user, "meera": boss, "ravi": ravi, "asha": asha}


def _route(business_id: str, kind: str, lead_id: str) -> list[tuple[str, str]]:
    with session_scope() as s:
        return [
            (r.channel, r.address) for r in AlertRouter(s, business_id).recipients(kind, s.get(Lead, lead_id))
        ]


def _prefs(client: TestClient, email: str, **prefs) -> None:  # noqa: ANN003
    headers = login(client, email)
    current = client.get("/api/me/alerts", headers=headers).json()
    body = {k: current[k] for k in ("email_on", "telegram_chat_id", "kinds")} | prefs
    assert client.put("/api/me/alerts", json=body, headers=headers).status_code == 200


def test_routing_owner_admins_and_shop_address(
    client: TestClient,
    team,
    auth_headers: dict,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    bid = team["owner"].business_id
    monkeypatch.setattr(get_settings(), "alert_email_to", "shop@example.com")
    owned = _lead(bid, assigned_user_id=team["ravi"].user_id)
    unowned = _lead(bid)

    # Owned: the owner, plus the shop address (default "all"). Unowned: every admin + the shop.
    assert _route(bid, "hot_lead", owned) == [("email", "ravi@example.com"), ("email", "shop@example.com")]
    assert _route(bid, "hot_lead", unowned) == [
        ("email", "owner@example.com"), ("email", "meera@example.com"), ("email", "shop@example.com")
    ]  # fmt: skip
    # "New lead for you" is for the owner only, never the shop.
    assert _route(bid, "lead_assigned", owned) == [("email", "ravi@example.com")]

    alerts = client.get("/api/settings/alerts", headers=auth_headers).json()
    client.put("/api/settings/alerts", json={**alerts, "admins_copy": ["hot_lead"], "shop_address": "unowned"},
               headers=auth_headers)  # fmt: skip
    assert _route(bid, "hot_lead", owned) == [
        ("email", "ravi@example.com"), ("email", "owner@example.com"), ("email", "meera@example.com")
    ]  # fmt: skip
    assert _route(bid, "handoff", owned) == [("email", "ravi@example.com")]
    assert ("email", "shop@example.com") in _route(bid, "handoff", unowned)

    # Each person's own choices: Ravi wants Telegram and no email; Meera doesn't want hot leads.
    _prefs(client, "ravi@example.com", email_on=False, telegram_chat_id="5551234")
    _prefs(client, "meera@example.com", kinds=["handoff"])
    assert _route(bid, "hot_lead", owned) == [("telegram", "5551234"), ("email", "owner@example.com")]

    # An owner who left: their leads' alerts go to the admins instead.
    with session_scope() as s:
        s.get(User, team["ravi"].user_id).is_active = False
    assert _route(bid, "hot_lead", owned) == [("email", "owner@example.com"), ("email", "shop@example.com")]


def test_the_same_address_never_gets_an_alert_twice(team, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(
        get_settings(), "alert_email_to", "Owner@Example.com"
    )  # the shop's address is the owner's
    unowned = _lead(team["owner"].business_id)
    emails = [a.casefold() for c, a in _route(team["owner"].business_id, "hot_lead", unowned) if c == "email"]
    assert emails.count("owner@example.com") == 1


def test_each_recipient_is_retried_on_its_own_and_names_show_on_the_alert(
    client: TestClient,
    team,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    monkeypatch.setattr(get_settings(), "alerts_mode", "live")
    email = FakeAlertSender("email")
    telegram = FakeAlertSender("telegram", fail=True)
    monkeypatch.setattr(notify_mod, "get_alert_senders", lambda: {"email": email, "telegram": telegram})
    monkeypatch.setattr("app.services.alert_routing.channels_available", lambda: ("email", "telegram"))
    _prefs(client, "ravi@example.com", telegram_chat_id="777")
    lead_id = _lead(team["owner"].business_id, assigned_user_id=team["ravi"].user_id)
    with session_scope() as s:
        notify(s, s.get(Lead, lead_id), NotificationKind.HOT_LEAD, "Hot.", "hot:1")
    assert deliver_notifications() == {"queued": 1}
    with session_scope() as s:
        for d in s.scalars(select(NotificationDelivery)):
            d.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        n = s.scalar(select(Notification))
        n.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    telegram.fail = False
    assert deliver_notifications() == {"sent": 1}
    assert [a for a, _, _ in email.sent] == ["ravi@example.com"]  # once, though the alert was tried twice
    assert [a for a, _, _ in telegram.sent] == ["777"]
    seen = client.get("/api/notifications", headers=login(client, "ravi@example.com")).json()
    assert seen[0]["sent_to"] == [
        {"to": "Ravi", "channel": "email", "status": "sent", "error": None},
        {"to": "Ravi", "channel": "telegram", "status": "sent", "error": None},
    ]
    assert "777" not in json.dumps(seen) and "ravi@example.com" not in json.dumps(seen[0]["sent_to"])


def test_an_alert_with_nobody_to_send_to_is_logged_not_stuck(team, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    for admin in ("owner@example.com", "meera@example.com"):
        with session_scope() as s:
            uid = s.scalar(select(User.user_id).where(User.email == admin))
            from app.db.models import AlertPreference

            s.add(AlertPreference(user_id=uid, business_id=team["owner"].business_id, email_on=False,
                                  telegram_chat_id="", kinds=[]))  # fmt: skip
    lead_id = _lead(team["owner"].business_id)
    with session_scope() as s:
        notify(s, s.get(Lead, lead_id), NotificationKind.HANDOFF, "Needs a person.", "h:1")
    assert deliver_notifications() == {"logged": 1}
    with session_scope() as s:
        assert s.scalars(select(NotificationDelivery)).all() == []


def test_alert_settings_api_and_the_test_button(
    client: TestClient, sales_headers: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.alert_routing import AlertPreferenceService

    monkeypatch.setattr(AlertPreferenceService, "_last_test", {})
    mine = client.get("/api/me/alerts", headers=sales_headers).json()
    assert mine["email"] == "ravi@example.com" and mine["email_on"] is True and mine["mode"] == "log"
    assert len(mine["kinds"]) == 5
    bad = client.put("/api/me/alerts", json={**mine, "telegram_chat_id": "not a chat"}, headers=sales_headers)
    assert bad.status_code == 422
    saved = client.put(
        "/api/me/alerts",
        json={"email_on": True, "telegram_chat_id": "-100123", "kinds": ["handoff", "hot_lead", "hot_lead"]},
        headers=sales_headers,
    ).json()
    assert saved["kinds"] == ["hot_lead", "handoff"]
    [audit] = _audits("alerts.preferences_changed")
    assert audit.detail["telegram"] is True and "-100123" not in json.dumps(audit.detail)
    results = client.post("/api/me/alerts/test", headers=sales_headers).json()
    assert [(r["channel"], r["result"]) for r in results] == [
        ("email", "logged"), ("telegram", "logged"), ("push", "off"),  # Week 12: no device yet
    ]  # fmt: skip
    again = client.post("/api/me/alerts/test", headers=sales_headers)
    assert again.status_code == 422 and "half a minute" in again.json()["detail"]

    monkeypatch.setattr(AlertPreferenceService, "_last_test", {})
    monkeypatch.setattr(get_settings(), "alerts_mode", "live")
    email = FakeAlertSender("email")
    monkeypatch.setattr("app.services.alert_routing.get_alert_senders", lambda: {"email": email})
    results = client.post("/api/me/alerts/test", headers=sales_headers).json()
    assert [(r["channel"], r["result"]) for r in results] == [
        ("email", "sent"),
        ("telegram", "failed"),
        ("push", "off"),
    ]
    assert email.sent[0][0] == "ravi@example.com"


def test_lead_assigned_alerts_reach_the_new_owner(
    client: TestClient,
    team,
    auth_headers: dict,  # noqa: ANN001
) -> None:
    lead_id = _lead(team["owner"].business_id)
    client.post(f"/api/leads/{lead_id}/assign", json={"user_id": team["asha"].user_id}, headers=auth_headers)
    assert deliver_notifications() == {"logged": 1}
    with session_scope() as s:
        assert [(d.channel, d.address) for d in s.scalars(select(NotificationDelivery))] == [
            ("email", "asha@example.com")
        ]


# ============================================================ sign-in lockout (D-052)


def _try(client: TestClient, email: str, password: str):  # noqa: ANN202
    return client.post("/api/auth/login", data={"username": email, "password": password})


def test_five_wrong_passwords_lock_the_email_even_against_the_right_one(
    client: TestClient,
    user,
    auth_headers: dict,  # noqa: ANN001
) -> None:
    for _ in range(4):
        assert _try(client, "owner@example.com", "wrong-guess").status_code == 401
    assert _try(client, "owner@example.com", "wrong-guess").status_code == 401  # the 5th starts the lock
    locked = _try(client, "owner@example.com", TEST_PASSWORD)
    assert locked.status_code == 429 and "Try again in 15 minutes" in locked.json()["detail"]
    assert 800 < int(locked.headers["Retry-After"]) <= 900
    [audit] = _audits("auth.login_locked")
    assert audit.detail["failures"] == "5"
    with session_scope() as s:
        outcomes = s.scalars(select(SignInAttempt.outcome).order_by(SignInAttempt.created_at)).all()
    assert outcomes[-1] == SignInOutcome.REFUSED and outcomes.count("failure") == 5


def test_unknown_emails_lock_the_same_way(client: TestClient) -> None:
    answers = [_try(client, "nobody@example.com", "x").status_code for _ in range(6)]
    assert answers == [401, 401, 401, 401, 401, 429]


def test_lock_lengths_grow_and_success_starts_again(user) -> None:  # noqa: ANN001
    assert [POLICY.lock_length(n) for n in (4, 5, 9, 10, 15, 40)] == [
        None, timedelta(minutes=15), timedelta(minutes=15), timedelta(hours=1),
        timedelta(hours=24), timedelta(hours=24),
    ]  # fmt: skip
    t0 = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    with session_scope() as s:
        g = SignInGuard(s)
        for i in range(5):
            g.record("a@x.com", "1.1.1.1", SignInOutcome.FAILURE, t0 + timedelta(seconds=i))
        assert g.state("a@x.com", now=t0 + timedelta(minutes=14)).locked
        assert not g.state("a@x.com", now=t0 + timedelta(minutes=16)).locked  # lock over
        g.record("a@x.com", "1.1.1.1", SignInOutcome.SUCCESS, t0 + timedelta(minutes=17))
        g.record("a@x.com", "1.1.1.1", SignInOutcome.FAILURE, t0 + timedelta(minutes=18))
        assert g.state("a@x.com", now=t0 + timedelta(minutes=19)).failures_in_a_row == 1
        # Failures older than a day are forgotten.
        assert g.state("a@x.com", now=t0 + timedelta(days=2)).failures_in_a_row == 0


def test_one_address_trying_many_emails_is_refused(client: TestClient, user) -> None:  # noqa: ANN001
    now = datetime.now(UTC)
    with session_scope() as s:
        g = SignInGuard(s)
        for i in range(POLICY.ip_max_failures):
            g.record(f"guess{i}@example.com", "testclient", SignInOutcome.FAILURE, now - timedelta(seconds=i))
    refused = _try(client, "owner@example.com", TEST_PASSWORD)
    assert refused.status_code == 429  # the right password, but from an address that is guessing
    assert _try(client, "owner@example.com", TEST_PASSWORD).headers.get("Retry-After")


def test_admin_sees_the_lock_and_unlocks_and_a_reset_unlocks_too(
    client: TestClient,
    user,
    salesperson,
    auth_headers: dict,  # noqa: ANN001
) -> None:
    for _ in range(5):
        _try(client, "ravi@example.com", "nope")
    member = next(
        m for m in client.get("/api/team", headers=auth_headers).json() if m["email"] == "ravi@example.com"
    )
    assert member["locked_until"] and member["failed_sign_ins"] == 5 and member["alert_channels"] == ["email"]
    assert _try(client, "ravi@example.com", TEST_PASSWORD).status_code == 429
    r = client.post(f"/api/team/{salesperson.user_id}/unlock", headers=auth_headers)
    assert r.status_code == 200 and r.json()["locked_until"] is None and r.json()["failed_sign_ins"] == 0
    assert _try(client, "ravi@example.com", TEST_PASSWORD).status_code == 200
    [audit] = _audits("team.login_unlocked")
    assert audit.detail["was_locked"] is True and audit.detail["failures"] == 5

    for _ in range(5):
        _try(client, "ravi@example.com", "nope")
    creds = client.post(f"/api/team/{salesperson.user_id}/reset-password", headers=auth_headers).json()
    assert _try(client, "ravi@example.com", creds["temporary_password"]).status_code == 200
    sales = login(client, "ravi@example.com", creds["temporary_password"])
    assert client.post(f"/api/team/{user.user_id}/unlock", headers=sales).status_code == 403


def test_old_attempts_are_pruned(user) -> None:  # noqa: ANN001
    with session_scope() as s:
        g = SignInGuard(s)
        g.record("a@x.com", "", SignInOutcome.FAILURE, datetime.now(UTC) - timedelta(days=31))
        g.record("a@x.com", "", SignInOutcome.FAILURE, datetime.now(UTC) - timedelta(days=1))
        assert g.prune() == 1


# ============================================================ catalog files (D-053)


def _skus() -> list[str]:
    with session_scope() as s:
        return list(s.scalars(select(Product.sku).order_by(Product.sku)))


def _upload(client: TestClient, headers: dict, name: str, content: str | bytes, apply: bool = False):  # noqa: ANN202
    data = content.encode("utf-8") if isinstance(content, str) else content
    return client.post(
        f"/api/products/import?apply={'true' if apply else 'false'}",
        files={"file": (name, data)},
        headers=headers,
    )


def test_export_then_import_is_a_round_trip(client: TestClient, auth_headers: dict, catalog) -> None:  # noqa: ANN001
    csv_file = client.get("/api/products/export?format=csv", headers=auth_headers)
    assert csv_file.headers["content-disposition"].startswith('attachment; filename="catalog-')
    assert csv_file.content.startswith(b"\xef\xbb\xbf") and b"attr:" in csv_file.content
    preview = _upload(client, auth_headers, "catalog.csv", csv_file.content).json()
    assert preview["ok"] and preview["unchanged"] == len(_skus()) > 0 and preview["updated"] == 0
    js = client.get("/api/products/export?format=json", headers=auth_headers)
    again = _upload(client, auth_headers, "catalog.json", js.content).json()
    assert again["unchanged"] == len(_skus())


def test_import_preview_then_apply(
    client: TestClient, auth_headers: dict, sales_headers: dict, catalog
) -> None:  # noqa: ANN001
    sku = _skus()[0]
    # Excel in some countries: semicolons, a ₹ price with a comma; no stock column at all.
    text = (
        "sku;name;category;price;attr:warranty_years\n"
        f"{sku};Renamed Fryer;Air Fryers;₹ 4,199;3\n"
        "NEW-1;Steam Iron;Irons;1299;1\n"
    )
    preview = _upload(client, auth_headers, "mine.csv", text).json()
    rows = {r["sku"]: r for r in preview["rows"]}
    assert preview["ok"] and not preview["applied"]
    assert rows["NEW-1"]["action"] == "create"
    assert rows[sku]["action"] == "update" and rows[sku]["changes"] == ["name", "price", "key_attributes"]
    with session_scope() as s:
        assert s.scalar(select(Product).where(Product.sku == "NEW-1")) is None  # preview saves nothing
        stock_before = s.scalar(select(Product.stock_status).where(Product.sku == sku))
    assert _upload(client, sales_headers, "mine.csv", text).status_code == 403
    assert client.get("/api/products/export", headers=sales_headers).status_code == 200

    done = _upload(client, auth_headers, "mine.csv", text, apply=True).json()
    assert done["applied"] and done["created"] == 1 and done["updated"] == 1
    with session_scope() as s:
        p1 = s.scalar(select(Product).where(Product.sku == sku))
        assert (p1.name, p1.price, p1.key_attributes, p1.stock_status) == (
            "Renamed Fryer", Decimal("4199.00"), {"warranty_years": 3}, stock_before
        )  # fmt: skip
    [audit] = _audits("catalog.imported")
    assert (audit.detail["created"], audit.detail["updated"], audit.detail["file"]) == (1, 1, "mine.csv")


def test_a_file_with_any_error_saves_nothing(client: TestClient, auth_headers: dict, catalog) -> None:  # noqa: ANN001
    text = (
        "sku,name,category,price\nOK-1,Kettle,Kettles,999\nBAD-1,,Kettles,abc\nOK-1,Kettle again,Kettles,5\n"
    )
    r = _upload(client, auth_headers, "x.csv", text, apply=True).json()
    assert not r["ok"] and not r["applied"] and r["errors"] == 2
    bad = {r2["row"]: r2 for r2 in r["rows"] if r2["action"] == "error"}
    assert (
        set(bad) == {3, 4}
        and any("price" in e for e in bad[3]["errors"])
        and bad[4]["errors"] == ["sku: also on row 2"]
    )
    with session_scope() as s:
        assert s.scalar(select(Product).where(Product.sku == "OK-1")) is None
    for name, content, msg in [
        ("c.xlsx", b"PK", "Save the sheet as CSV"),
        ("c.pdf", b"x", "Upload a .csv or .json"),
        ("c.csv", "name,price\nA,1\n", 'including "sku"'),
        ("c.json", "{oops", "not valid JSON"),
        ("c.csv", b"\xff\xfe\x00bad", "UTF-8"),
        ("c.csv", "sku,name\n", "no products"),
    ]:
        resp = _upload(client, auth_headers, name, content)
        assert resp.status_code == 422 and msg in resp.json()["detail"], (name, resp.text)


def test_business_row_is_the_profile(user) -> None:  # noqa: ANN001
    with session_scope() as s:
        s.get(Business, user.business_id).business_name = ""
    with session_scope() as s:
        from app.services.business_settings import business_name

        assert business_name(s, user.business_id) == get_settings().business_name  # .env when blank
    assert len(SETTINGS) == len(SECTIONS)


def test_only_admins_save_settings_even_from_code(user, salesperson) -> None:  # noqa: ANN001
    """The store checks too, not just the API: a script or service can't save as a salesperson."""
    from app.domain.errors import PermissionDenied
    from app.domain.principal import Principal

    sales = Principal.for_user(
        user_id=salesperson.user_id,
        business_id=user.business_id,
        email="ravi@example.com",
        role="salesperson",
    )
    with session_scope() as s:
        with pytest.raises(PermissionDenied):
            RATES.save(s, sales, RATES.load(s, user.business_id))
        assert not RATES.is_saved(s, user.business_id)
