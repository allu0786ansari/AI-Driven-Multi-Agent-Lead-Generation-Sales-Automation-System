"""Week 12: notifications on phones (Web Push), the go-live checklist, and the comparison with the
figures from before automation (D-066 - D-068)."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.alerts import webpush
from app.alerts.notify import deliver_notifications, notify
from app.config import get_settings
from app.db.enums import NotificationKind
from app.db.models import Lead, NotificationDelivery, PushSubscription
from app.db.session import session_scope
from tests.conftest import login

FCM = "https://fcm.googleapis.com/fcm/send/"


class Browser:
    """A browser's push subscription: its own key pair, as Chrome would make it."""

    def __init__(self, name: str = "abc") -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = os.urandom(16)
        self.endpoint = FCM + name

    def subscription(self, label: str = "Chrome on Android") -> dict:
        raw = self.key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        return {
            "endpoint": self.endpoint,
            "keys": {"p256dh": webpush.b64u(raw), "auth": webpush.b64u(self.auth)},
            "label": label,
        }

    def read(self, body: bytes) -> dict:
        import http_ece

        return json.loads(
            http_ece.decrypt(body, private_key=self.key, auth_secret=self.auth, version="aes128gcm")
        )


@pytest.fixture
def push_service() -> Iterator[list[httpx.Request]]:
    """Stands in for Google's push service; answers 201, or 410 for endpoints ending in "gone"."""
    received: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(410 if str(request.url).endswith("gone") else 201)

    webpush.TEST_TRANSPORT = httpx.MockTransport(handler)
    yield received
    webpush.TEST_TRANSPORT = None


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Iterator:  # noqa: ANN001
    def set_(**values: str) -> None:
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield set_
    get_settings.cache_clear()


# ------------------------------------------------------------------ Web Push standards


def test_encryption_matches_rfc_8291_and_the_reference_decoder() -> None:
    # RFC 8291 Appendix A, byte for byte.
    sender = ec.derive_private_key(
        int.from_bytes(webpush.unb64u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1()
    )
    body = webpush.encrypt(
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg",
        b"When I grow up, I want to be a watermelon",
        salt=webpush.unb64u("DGv6ra1nlYgDCS1FRnbzlw"),
        sender=sender,
    )
    assert webpush.b64u(body) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK"
        "6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )
    browser = Browser()
    sub = browser.subscription()
    sealed = webpush.encrypt(sub["keys"]["p256dh"], sub["keys"]["auth"], b'{"title": "Hot lead"}')
    assert browser.read(sealed) == {"title": "Hot lead"}


def test_vapid_keys_are_made_once_and_sign_for_the_push_service(user) -> None:  # noqa: ANN001
    with session_scope() as s:
        keys = webpush.vapid_keys(s)
    with session_scope() as s:
        assert webpush.vapid_keys(s).public_key_b64 == keys.public_key_b64  # kept (and in backups)
    header = keys.headers(FCM + "x", "mailto:owner@shop.in")["Authorization"]
    token = header.split("t=")[1].split(",")[0]
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64u(keys.public_key_b64))
    claims = jwt.decode(token, public, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert claims["sub"] == "mailto:owner@shop.in" and header.endswith(f"k={keys.public_key_b64}")


# ------------------------------------------------------------------ turning notifications on


def test_turning_notifications_on_and_off(client: TestClient, user, salesperson, sales_headers) -> None:  # noqa: ANN001
    info = client.get("/api/me/push", headers=sales_headers).json()
    assert len(webpush.unb64u(info["public_key"])) == 65 and info["devices"] == []
    phone = Browser("ravi-phone")
    added = client.post("/api/me/push", headers=sales_headers, json=phone.subscription())
    assert added.status_code == 200 and [d["label"] for d in added.json()["devices"]] == ["Chrome on Android"]
    again = client.post("/api/me/push", headers=sales_headers, json=phone.subscription("Chrome on Android"))
    assert len(again.json()["devices"]) == 1  # the same device twice is one device

    evil = phone.subscription() | {"endpoint": "https://attacker.example/collect"}
    refused = client.post("/api/me/push", headers=sales_headers, json=evil)
    assert refused.status_code == 422 and "push service is not supported" in refused.text
    plain_http = phone.subscription() | {"endpoint": "http://fcm.googleapis.com/fcm/send/x"}
    assert client.post("/api/me/push", headers=sales_headers, json=plain_http).status_code == 422
    bad_keys = phone.subscription()
    bad_keys["keys"]["auth"] = "short"
    assert client.post("/api/me/push", headers=sales_headers, json=bad_keys).status_code == 422

    device = added.json()["devices"][0]["subscription_id"]
    admin = login(client, user.email)
    assert client.delete(f"/api/me/push/{device}", headers=admin).status_code == 404  # not theirs
    assert client.delete(f"/api/me/push/{device}", headers=sales_headers).json()["devices"] == []


def test_a_hot_lead_pops_up_on_the_owners_phone(
    client: TestClient, user, salesperson, sales_headers, push_service
) -> None:  # noqa: ANN001
    phone = Browser("ravi-phone")
    client.post("/api/me/push", headers=sales_headers, json=phone.subscription())
    with session_scope() as s:
        lead = Lead(business_id=user.business_id, name="Kiran", contact_phone="+919811111111",
                    assigned_user_id=salesperson.user_id, lead_id="L1")  # fmt: skip
        s.add(lead)
        s.flush()
        notify(s, lead, NotificationKind.HOT_LEAD, "Wants 2 air fryers this week", "hot:L1")
    deliver_notifications()  # ALERTS_MODE=log: email is only logged, the team's own devices still get it

    (request,) = push_service
    assert str(request.url) == phone.endpoint
    assert request.headers["content-encoding"] == "aes128gcm" and request.headers["ttl"] == "86400"
    assert request.headers["authorization"].startswith("vapid t=")
    shown = phone.read(request.content)
    assert shown["title"] == "🔥 Hot lead: Kiran (+919811111111)" and shown["url"] == "/leads/L1"
    assert "Wants 2 air fryers this week" in shown["body"]
    with session_scope() as s:
        channels = {d.channel: d.status for d in s.scalars(select(NotificationDelivery))}
        assert channels == {"email": "logged", "push": "sent"}
        assert s.scalar(select(PushSubscription.last_ok_at)) is not None


def test_a_phone_that_unsubscribed_is_forgotten(
    client: TestClient, user, salesperson, sales_headers, push_service
) -> None:  # noqa: ANN001
    client.post("/api/me/push", headers=sales_headers, json=Browser("old-phone-gone").subscription())
    with session_scope() as s:
        lead = Lead(
            business_id=user.business_id, name="Kiran", assigned_user_id=salesperson.user_id, lead_id="L1"
        )
        s.add(lead)
        s.flush()
        notify(s, lead, NotificationKind.HANDOFF, "Asked for a call", "handoff:L1")
    deliver_notifications()
    with session_scope() as s:
        assert s.scalars(select(PushSubscription)).all() == []
        push = s.scalar(select(NotificationDelivery).where(NotificationDelivery.channel == "push"))
        assert (
            push.status == "queued" and "no longer subscribed" in push.error
        )  # tried again later, then failed


def test_push_can_be_switched_off_and_is_in_the_test_button(
    client: TestClient, user, salesperson, sales_headers, push_service
) -> None:  # noqa: ANN001
    client.post("/api/me/push", headers=sales_headers, json=Browser().subscription())
    results = client.post("/api/me/alerts/test", headers=sales_headers).json()
    assert {"channel": "push", "result": "sent", "error": None} in results
    prefs = client.get("/api/me/alerts", headers=sales_headers).json()
    prefs["push_on"] = False
    client.put("/api/me/alerts", headers=sales_headers, json=prefs)
    with session_scope() as s:
        lead = Lead(
            business_id=user.business_id, name="Kiran", assigned_user_id=salesperson.user_id, lead_id="L1"
        )
        s.add(lead)
        s.flush()
        notify(s, lead, NotificationKind.HOT_LEAD, "x", "hot:L1")
    deliver_notifications()
    assert len(push_service) == 1  # only the test
    with session_scope() as s:
        assert s.scalar(select(NotificationDelivery).where(NotificationDelivery.channel == "push")) is None


def test_the_app_can_be_installed(client: TestClient) -> None:
    from pathlib import Path

    public = Path(__file__).resolve().parents[2] / "frontend" / "public"
    manifest = json.loads((public / "manifest.webmanifest").read_text())
    assert manifest["display"] == "standalone" and manifest["start_url"] == "/leads"
    sizes = {i["sizes"] for i in manifest["icons"]}
    assert {"192x192", "512x512"} <= sizes and any(i.get("purpose") == "maskable" for i in manifest["icons"])
    for icon in manifest["icons"]:
        assert (public / icon["src"].lstrip("/")).exists()
    sw = (public / "sw.js").read_text()
    assert 'addEventListener("push"' in sw and 'addEventListener("notificationclick"' in sw


# ------------------------------------------------------------------ go-live checklist


class FakeLLM:
    def __init__(self, seconds: float = 0.0, fail: bool = False) -> None:
        self.seconds, self.fail = seconds, fail

    def chat(self, messages, **_kw):  # noqa: ANN001, ANN201
        import time

        if self.fail:
            raise RuntimeError("connection refused")
        time.sleep(self.seconds)
        return None


LIVE = {
    "META_API_MODE": "live", "META_APP_SECRET": "s" * 32, "META_VERIFY_TOKEN": "v" * 24, "JWT_SECRET": "j" * 40,
    "WHATSAPP_ACCESS_TOKEN": "wa-token", "WHATSAPP_PHONE_NUMBER_ID": "PN1", "WHATSAPP_BUSINESS_ACCOUNT_ID": "WABA1",
    "WHATSAPP_DISPLAY_NUMBER": "919876543210", "META_PAGE_ID": "PAGE1", "META_PAGE_ACCESS_TOKEN": "page-token",
    "INSTAGRAM_ACCOUNT_ID": "IG1", "DASHBOARD_URL": "https://desk.shop.in", "LLM_PROVIDER": "ollama",
    "ALERTS_MODE": "live", "SMTP_HOST": "smtp.shop.in", "EMAIL_FROM": "desk@shop.in", "ALERT_CHANNELS": "email,telegram",
    "TELEGRAM_BOT_TOKEN": "123:abc", "EMBEDDING_PROVIDER": "ollama",
}  # fmt: skip


def meta_and_server(overrides: dict | None = None) -> httpx.MockTransport:
    """Meta's Graph API, Telegram, and this server seen from the internet."""
    from app import __version__

    o = overrides or {}

    def handler(request: httpx.Request) -> httpx.Response:
        url = request.url
        path = url.path
        if url.host == "desk.shop.in":
            if path == "/api/health":
                return httpx.Response(200, json={"version": o.get("version", __version__)})
            if path == "/webhooks/whatsapp":
                return httpx.Response(200, text=o.get("challenge", url.params["hub.challenge"]))
        if url.host == "api.telegram.org":
            return httpx.Response(200, json={"ok": True, "result": {"username": "shop_alerts_bot"}})
        if path.endswith("/PN1"):
            return httpx.Response(200, json={"display_phone_number": "+91 98765 43210", "verified_name": "Sharma Kitchen",
                                             "quality_rating": o.get("quality", "GREEN"), "name_status": "APPROVED"})  # fmt: skip
        if path.endswith("/WABA1/subscribed_apps"):
            return httpx.Response(200, json={"data": [{"whatsapp_business_api_data": {"id": "APP"}}]})
        if path.endswith("/WABA1/message_templates"):
            status = o.get("template_status", "APPROVED")
            return httpx.Response(200, json={"data": [
                {"name": "lead_form_welcome", "status": status, "language": "en", "category": "MARKETING",
                 "components": [{"type": "BODY", "text": "Hi {{1}}, thanks for asking about {{2}}!"}]},
                {"name": "nurture_followup_1", "status": "APPROVED", "language": "en", "category": "MARKETING",
                 "components": [{"type": "BODY", "text": "Hi {{1}}, still thinking about {{2}}?"}]},
                {"name": "nurture_offer", "status": "APPROVED", "language": "en", "category": "MARKETING",
                 "components": [{"type": "BODY", "text": "{{1}}, {{2}}: {{3}}"}]},
                {"name": "nurture_last_check", "status": "APPROVED", "language": "en", "category": "MARKETING",
                 "components": [{"type": "BODY", "text": "{{1}}, shall we keep {{2}} for you?"}]},
            ]})  # fmt: skip
        if path.endswith("/PAGE1"):
            return httpx.Response(200, json={"name": "Sharma Kitchen"})
        if path.endswith("/PAGE1/subscribed_apps"):
            return httpx.Response(
                200,
                json={"data": [{"subscribed_fields": o.get("page_fields", ["leadgen", "feed", "messages"])}]},
            )
        if path.endswith("/IG1"):
            return httpx.Response(200, json={"username": "sharmakitchen"})
        return httpx.Response(404, json={"error": {"message": f"unexpected {path}", "code": 100}})

    return httpx.MockTransport(handler)


def _ready_business(user, salesperson) -> None:  # noqa: ANN001
    from app.analytics.baseline import SECTION as BASELINE
    from app.analytics.baseline import BaselineFigures
    from app.db.models import Product
    from app.ops import status
    from app.ops.retention import SECTION as RETENTION
    from app.ops.retention import RetentionPolicy
    from tests.conftest import add_member

    add_member(user.business_id, "second-admin@example.com", role="admin")
    with session_scope() as s:
        s.add(Product(business_id=user.business_id, sku="K1", name="Kettle", category="Kettles", price=999))
        RETENTION.write(s, user.business_id, RetentionPolicy(erase_inactive_after_months=24))
        BASELINE.write(s, user.business_id, BaselineFigures(first_response_minutes=180))
        from app.privacy import SECTION as PRIVACY  # Week 13
        from app.privacy import PrivacyContact

        PRIVACY.write(s, user.business_id, PrivacyContact(contact_email="privacy@shop.in"))
        status.write(s, "offsite_backup", ok=True, target="bucket x", name="backups/a.db.enc")
        status.write(s, "uptime_ping", ok=True)
        s.add(PushSubscription(business_id=user.business_id, user_id=salesperson.user_id, endpoint=FCM + "r",
                               p256dh="x", auth="y"))  # fmt: skip


def _check(user, transport, llm=None, cert_days=90.0, smtp_ok=True) -> dict:  # noqa: ANN001
    from app.ops.golive import GoLiveCheck

    def smtp(_s) -> None:  # noqa: ANN001
        if not smtp_ok:
            raise OSError("authentication failed")

    with session_scope() as s:
        return GoLiveCheck(
            s, user.business_id, transport=transport, certificate_days=lambda _h: cert_days,
            smtp_login=smtp, llm=llm or FakeLLM(),
        ).run()  # fmt: skip


def _by_key(result: dict) -> dict[str, dict]:
    return {f"{i['area']}:{i['key']}": i for i in result["items"]}


def test_a_ready_installation_passes_every_check(user, salesperson, env) -> None:  # noqa: ANN001
    env(**LIVE, OFFSITE_BACKUP="s3", S3_BUCKET="b", S3_ACCESS_KEY_ID="k", S3_SECRET_ACCESS_KEY="s",
        BACKUP_ENCRYPTION_KEY="A" * 43 + "=", HEALTHCHECK_PING_URL="https://hc-ping.com/x")  # fmt: skip
    _ready_business(user, salesperson)
    result = _check(user, meta_and_server())
    not_ok = [i for i in result["items"] if i["status"] != "ok"]
    assert not_ok == [] and result["ready"] is True, not_ok
    items = _by_key(result)
    assert "+91 98765 43210 (Sharma Kitchen): quality green" in items["Meta:whatsapp"]["detail"]
    assert items["Meta:templates"]["detail"] == "All 4 used templates are approved and match"


@pytest.mark.parametrize(
    ("change", "key", "status", "text"),
    [
        ({"template_status": "PENDING"}, "Meta:templates", "bad", "which Meta has not approved (PENDING)"),
        ({"quality": "RED"}, "Meta:whatsapp", "bad", "quality red"),
        ({"page_fields": ["feed"]}, "Meta:page", "warn", "not subscribed to leadgen, messages"),
        ({"challenge": "wrong"}, "Server:webhook", "bad", "did not come back"),
        ({"version": "0.1"}, "Server:reachable", "bad", "not as this server"),
    ],
)  # fmt: skip
def test_what_the_checklist_catches(user, salesperson, env, change, key, status, text) -> None:  # noqa: ANN001
    env(**LIVE)
    _ready_business(user, salesperson)
    item = _by_key(_check(user, meta_and_server(change)))[key]
    assert item["status"] == status and text in item["detail"], item


def test_model_speed_certificate_email_and_unreachable_people(user, salesperson, env) -> None:  # noqa: ANN001
    env(**LIVE, WORKER_CONCURRENCY="1")
    _ready_business(user, salesperson)
    from tests.conftest import add_member

    add_member(user.business_id, "asha@example.com")  # no device, and email is not working below
    items = _by_key(_check(user, meta_and_server(), llm=FakeLLM(seconds=0.2), cert_days=5, smtp_ok=False))
    assert (
        items["Server:certificate"]["status"] == "warn"
        and "5 more days" in items["Server:certificate"]["detail"]
    )
    assert items["Alerts:smtp"]["status"] == "bad"
    assert items["Alerts:people"]["status"] == "warn" and "Asha" in items["Alerts:people"]["detail"]
    assert "If 10 customers write at once, the last waits about 2 s" in items["AI model:model"]["detail"]
    down = _by_key(_check(user, meta_and_server(), llm=FakeLLM(fail=True)))["AI model:model"]
    assert down["status"] == "bad" and "did not answer" in down["detail"]


def test_test_mode_is_not_ready_and_the_api_is_for_admins(
    client: TestClient, user, auth_headers, sales_headers
) -> None:  # noqa: ANN001
    result = client.get("/api/system/golive", headers=auth_headers).json()
    assert result["ready"] is False
    items = _by_key(result)
    assert items["Meta:mode"]["status"] == "bad" and items["Server:https"]["status"] == "bad"
    assert client.get("/api/system/golive", headers=sales_headers).status_code == 403


# ------------------------------------------------------------------ before and now


def test_before_and_now_on_the_analytics_page(client: TestClient, user, auth_headers) -> None:  # noqa: ANN001
    from datetime import timedelta

    from app.db.base import utcnow
    from app.db.models import Message

    summary = client.get("/api/analytics/summary", headers=auth_headers).json()
    assert summary["baseline"] is None  # nothing entered yet
    bad = client.put("/api/settings/baseline", headers=auth_headers,
                     json={"measured_from": "2026-09-30", "measured_to": "2026-09-01"})  # fmt: skip
    assert bad.status_code == 422
    assert (
        client.put("/api/settings/baseline", headers=auth_headers, json={"reply_rate_pct": 140}).status_code
        == 422
    )
    saved = client.put(
        "/api/settings/baseline", headers=auth_headers,
        json={"measured_from": "2026-09-01", "measured_to": "2026-09-30", "first_response_minutes": 180,
              "reply_rate_pct": 20, "conversion_pct": 50, "notes": "From the September register"},
    )  # fmt: skip
    assert saved.status_code == 200
    now = utcnow()
    with session_scope() as s:
        for i, bought in enumerate([True, False]):
            lead = Lead(business_id=user.business_id, lead_id=f"L{i}", source="ctwa_ad",
                        status="converted" if bought else "warm", created_at=now - timedelta(hours=2))  # fmt: skip
            s.add(lead)
            s.add(Message(business_id=user.business_id, lead_id=lead.lead_id, channel="whatsapp", direction="inbound",
                          sender="lead", text="hi", delivery_status="received", timestamp=now - timedelta(hours=2)))  # fmt: skip
            s.add(Message(business_id=user.business_id, lead_id=lead.lead_id, channel="whatsapp", direction="outbound",
                          sender="agent", text="hello", delivery_status="sent",
                          timestamp=now - timedelta(hours=2) + timedelta(seconds=30)))  # fmt: skip
    rows = {
        r["key"]: r
        for r in client.get("/api/analytics/summary", headers=auth_headers).json()["baseline"]["rows"]
    }
    assert rows["first_response_minutes"] == {
        "key": "first_response_minutes", "label": "Median first response (minutes)", "before": 180.0, "now": 0.5,
        "better": True,
    }  # fmt: skip
    assert rows["conversion_pct"]["before"] == 50 and rows["conversion_pct"]["now"] == 50.0
    assert rows["conversion_pct"]["better"] is None  # the same
    assert "cost_per_qualified_lead_inr" not in rows  # no "before" entered: not compared
