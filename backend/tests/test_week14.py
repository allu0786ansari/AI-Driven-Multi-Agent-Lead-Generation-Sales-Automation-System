"""Week 14: sessions, profile, your data, deleting accounts, the business export (D-076 to D-078),
error tracking (D-079), performance monitoring (D-080), the admin overview (D-081), staging (D-082)
and the schema step-back used by a manual rollback (D-083)."""

from __future__ import annotations

import csv
import io
import json
import logging
import sqlite3
import zipfile
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.auth.security import create_access_token, verify_password
from app.config import Settings, get_settings
from app.db.base import utcnow
from app.db.enums import EventStatus, NotificationKind
from app.db.models import (
    AuditEvent,
    ErrorEvent,
    ErrorGroup,
    InboundEvent,
    Lead,
    Message,
    Notification,
    OutboundEmail,
    PerfBucket,
    User,
    UserSession,
)
from app.db.session import session_scope
from app.domain.audit import AuditAction
from app.mail import outbox
from app.ops import config_check, perf, tracking
from app.ops.jobs import OpsJobs, record_monitoring
from app.security import headers_for
from app.services import sessions
from app.services.sessions import device_label
from tests.conftest import TEST_PASSWORD, add_member, register_business

CHROME_WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
SAFARI_IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/18.1 Mobile/15E148 Safari/604.1"
)


@pytest.fixture(autouse=True)
def clean_monitoring() -> Iterator[None]:
    tracking.TRACKER.clear()
    perf.RECORDER.clear()
    yield
    tracking.TRACKER.clear()
    perf.RECORDER.clear()


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Iterator:  # noqa: ANN001
    def set_(**values: str) -> None:
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield set_
    get_settings.cache_clear()


def sign_in(
    client: TestClient, email: str, ua: str = CHROME_WIN, password: str = TEST_PASSWORD
) -> dict[str, str]:
    r = client.post(
        "/api/auth/login", data={"username": email, "password": password}, headers={"User-Agent": ua}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}", "User-Agent": ua}


def actions() -> list[str]:
    with session_scope() as s:
        return list(s.scalars(select(AuditEvent.action).order_by(AuditEvent.created_at)))


# ============================================================ sessions (D-078)


@pytest.mark.parametrize(
    ("ua", "label"),
    [
        (CHROME_WIN, "Chrome on Windows"),
        (SAFARI_IPHONE, "Safari on iPhone"),
        (
            "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36 EdgA/131",
            "Edge on Android",
        ),
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 14.1; rv:132.0) Gecko/20100101 Firefox/132.0",
            "Firefox on Mac",
        ),
        ("python-httpx/0.28", "A script or app"),
        ("Python-urllib/3.12", "A script or app"),
        ("", "Unknown device"),
        (None, "Unknown device"),
    ],
)
def test_devices_get_plain_names(ua: str | None, label: str) -> None:
    assert device_label(ua) == label


def test_each_sign_in_is_a_device_and_this_one_is_first(client: TestClient, user) -> None:  # noqa: ANN001
    phone = sign_in(client, user.email, SAFARI_IPHONE)
    pc = sign_in(client, user.email, CHROME_WIN)
    listed = client.get("/api/auth/sessions", headers=pc).json()
    assert [s["device"] for s in listed] == ["Chrome on Windows", "Safari on iPhone"]
    assert [s["current"] for s in listed] == [True, False]
    assert listed[0]["ip"] == "testclient"
    assert client.get("/api/auth/sessions", headers=phone).json()[0]["device"] == "Safari on iPhone"


def test_signing_out_another_device_ends_only_that_one(client: TestClient, user) -> None:  # noqa: ANN001
    phone = sign_in(client, user.email, SAFARI_IPHONE)
    pc = sign_in(client, user.email, CHROME_WIN)
    phone_id = next(
        s["session_id"] for s in client.get("/api/auth/sessions", headers=pc).json() if not s["current"]
    )
    r = client.delete(f"/api/auth/sessions/{phone_id}", headers=pc)
    assert r.status_code == 200 and r.json() == {"signed_out_here": False, "ended": 1}
    assert client.get("/api/auth/me", headers=phone).status_code == 401
    assert client.get("/api/auth/me", headers=pc).status_code == 200
    assert AuditAction.SESSION_ENDED in actions()
    assert client.delete(f"/api/auth/sessions/{phone_id}", headers=pc).status_code == 404  # already ended


def test_signing_out_this_device_from_the_list(client: TestClient, user) -> None:  # noqa: ANN001
    pc = sign_in(client, user.email)
    mine = client.get("/api/auth/sessions", headers=pc).json()[0]["session_id"]
    assert client.delete(f"/api/auth/sessions/{mine}", headers=pc).json()["signed_out_here"] is True
    assert client.get("/api/auth/me", headers=pc).status_code == 401


def test_sign_out_all_other_devices(client: TestClient, user) -> None:  # noqa: ANN001
    others = [sign_in(client, user.email, SAFARI_IPHONE) for _ in range(2)]
    here = sign_in(client, user.email)
    assert client.post("/api/auth/sessions/end-others", headers=here).json()["ended"] == 2
    assert all(client.get("/api/auth/me", headers=h).status_code == 401 for h in others)
    assert [s["current"] for s in client.get("/api/auth/sessions", headers=here).json()] == [True]


def test_someone_elses_session_cant_be_ended(client: TestClient, user, salesperson) -> None:  # noqa: ANN001
    mine = sign_in(client, salesperson.email)
    theirs = sign_in(client, user.email)
    their_id = client.get("/api/auth/sessions", headers=theirs).json()[0]["session_id"]
    assert client.delete(f"/api/auth/sessions/{their_id}", headers=mine).status_code == 404
    assert client.get("/api/auth/me", headers=theirs).status_code == 200


def test_a_password_change_leaves_only_the_new_session(client: TestClient, user) -> None:  # noqa: ANN001
    sign_in(client, user.email, SAFARI_IPHONE)
    here = sign_in(client, user.email)
    r = client.post(
        "/api/auth/password",
        json={"current_password": TEST_PASSWORD, "new_password": "a brand new passphrase"},
        headers=here,
    )
    new = {"Authorization": f"Bearer {r.json()['access_token']}"}
    listed = client.get("/api/auth/sessions", headers=new).json()
    assert len(listed) == 1 and listed[0]["current"]


def test_a_token_from_before_week_14_is_adopted_and_can_be_ended(client: TestClient, user) -> None:  # noqa: ANN001
    old = {"Authorization": f"Bearer {create_access_token(user.user_id, version=0)}"}
    assert client.get("/api/auth/me", headers=old).status_code == 200
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(UserSession)) == 1
    here = sign_in(client, user.email)
    assert client.post("/api/auth/sessions/end-others", headers=here).json()["ended"] == 1
    assert client.get("/api/auth/me", headers=old).status_code == 401


def test_last_seen_is_written_at_most_once_a_minute(client: TestClient, user) -> None:  # noqa: ANN001
    here = sign_in(client, user.email)
    with session_scope() as s:
        row = s.scalars(select(UserSession)).one()
        first = row.last_seen_at
        row.last_seen_at = first - timedelta(minutes=5)
    client.get("/api/auth/me", headers=here)
    with session_scope() as s:
        touched = s.scalars(select(UserSession)).one().last_seen_at
    assert touched > first - timedelta(minutes=5)
    client.get("/api/auth/me", headers=here)
    with session_scope() as s:
        assert s.scalars(select(UserSession)).one().last_seen_at == touched  # not again within a minute


def test_an_admin_sees_and_ends_a_persons_devices(client: TestClient, user, salesperson) -> None:  # noqa: ANN001
    ravi_phone = sign_in(client, salesperson.email, SAFARI_IPHONE)
    ravi_pc = sign_in(client, salesperson.email)
    admin = sign_in(client, user.email)
    team = {m["email"]: m for m in client.get("/api/team", headers=admin).json()}
    assert team["ravi@example.com"]["active_sessions"] == 2
    listed = client.get(f"/api/team/{salesperson.user_id}/sessions", headers=admin).json()
    phone_id = next(s["session_id"] for s in listed if s["device"] == "Safari on iPhone")
    assert (
        client.delete(f"/api/team/{salesperson.user_id}/sessions/{phone_id}", headers=admin).status_code
        == 204
    )
    assert client.get("/api/auth/me", headers=ravi_phone).status_code == 401
    assert client.get("/api/auth/me", headers=ravi_pc).status_code == 200
    assert client.delete(f"/api/team/{salesperson.user_id}/sessions", headers=admin).json()["ended"] == 1
    assert client.get("/api/auth/me", headers=ravi_pc).status_code == 401
    assert {AuditAction.SESSION_ENDED_BY_ADMIN, AuditAction.SESSIONS_ENDED_BY_ADMIN} <= set(actions())
    # salespeople can't look at other people's devices
    other = sign_in(client, add_member(user.business_id, "priya@example.com").email)
    assert client.get(f"/api/team/{user.user_id}/sessions", headers=other).status_code == 403


def test_old_sessions_are_pruned(user) -> None:  # noqa: ANN001
    with session_scope() as s:
        u = s.get(User, user.user_id)
        svc = sessions.SessionService(s)
        svc.start(u, "old", utcnow() - timedelta(days=40))
        svc.start(u, "new", utcnow() + timedelta(hours=1))
    with session_scope() as s:
        assert sessions.prune(s) == 1
        assert [r.session_id for r in s.scalars(select(UserSession))] == ["new"]


# ============================================================ profile (D-076)


def test_profile_fields_are_saved_normalised_and_audited(client: TestClient, user) -> None:  # noqa: ANN001
    h = sign_in(client, user.email)
    r = client.patch(
        "/api/auth/me",
        json={"phone": "098765 43210", "job_title": "Store  manager", "theme": "dark"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    me = r.json()
    assert (me["phone"], me["job_title"], me["theme"]) == ("+919876543210", "Store manager", "dark")
    assert me["created_at"]
    with session_scope() as s:
        entry = s.scalars(select(AuditEvent).where(AuditEvent.action == AuditAction.PROFILE_CHANGED)).one()
        assert set(entry.detail["changes"]) == {"phone", "job_title", "theme"}
    # cleared with "", unchanged when left out
    assert client.patch("/api/auth/me", json={"phone": ""}, headers=h).json()["phone"] is None
    assert client.get("/api/auth/me", headers=h).json()["job_title"] == "Store manager"
    team = client.get("/api/team", headers=h).json()
    assert team[0]["job_title"] == "Store manager"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"phone": "12345"}, "phone number"),
        ({"job_title": "<script>"}, "job title"),
        ({"theme": "pink"}, ""),
        ({"name": ""}, ""),
    ],
)
def test_bad_profile_values_are_refused(client: TestClient, user, body: dict, message: str) -> None:  # noqa: ANN001
    r = client.patch("/api/auth/me", json=body, headers=sign_in(client, user.email))
    assert r.status_code == 422
    assert message in r.text


# ============================================================ your data, deleting (D-077)


def test_download_my_data(client: TestClient, user, salesperson) -> None:  # noqa: ANN001
    with session_scope() as s:
        lead = Lead(business_id=user.business_id, name="Meena", contact_phone="+919800000001",
                    assigned_user_id=salesperson.user_id, assigned_at=utcnow())  # fmt: skip
        s.add(lead)
        s.flush()
        s.add(Message(business_id=user.business_id, lead_id=lead.lead_id, channel="whatsapp", direction="outbound",
                      sender="salesperson", sent_by_user_id=salesperson.user_id, text="Here is the price"))  # fmt: skip
    h = sign_in(client, salesperson.email, SAFARI_IPHONE)
    r = client.get("/api/auth/me/export", headers=h)
    assert r.status_code == 200
    assert 'filename="lead-desk-my-data.json"' in r.headers["content-disposition"]
    data = r.json()
    assert data["account"]["email"] == "ravi@example.com"
    assert data["messages_you_sent"][0]["text"] == "Here is the price"
    assert data["leads_you_own"][0]["status"]
    assert data["sessions"][0]["device"] == "Safari on iPhone"
    assert "password_hash" not in r.text and "$2b$" not in r.text  # never the hash
    assert "Meena" not in r.text  # customers' details are the business's
    assert AuditAction.MY_DATA_EXPORTED in actions()
    for _ in range(4):
        assert client.get("/api/auth/me/export", headers=h).status_code == 200
    assert client.get("/api/auth/me/export", headers=h).status_code == 429


def test_delete_my_account(client: TestClient, user, salesperson) -> None:  # noqa: ANN001
    with session_scope() as s:
        s.add(Lead(business_id=user.business_id, lead_id="L1", name="Kiran", assigned_user_id=salesperson.user_id,
                   assigned_at=utcnow()))  # fmt: skip
    h = sign_in(client, salesperson.email)
    assert (
        client.post(
            "/api/auth/me/delete", json={"password": TEST_PASSWORD, "confirm": "delete"}, headers=h
        ).status_code
        == 422
    )
    r = client.post(
        "/api/auth/me/delete", json={"password": "wrong password here", "confirm": "DELETE"}, headers=h
    )
    assert r.status_code == 422 and "password" in r.text
    assert (
        client.post(
            "/api/auth/me/delete", json={"password": TEST_PASSWORD, "confirm": "DELETE"}, headers=h
        ).status_code
        == 204
    )
    assert client.get("/api/auth/me", headers=h).status_code == 401
    assert (
        client.post(
            "/api/auth/login", data={"username": "ravi@example.com", "password": TEST_PASSWORD}
        ).status_code
        == 401
    )
    with session_scope() as s:
        u = s.get(User, salesperson.user_id)
        assert u.name == "Deleted user" and u.email.endswith("@deleted.invalid") and u.password_hash == ""
        assert u.deleted_at is not None and not u.is_active and u.phone is None
        assert s.get(Lead, "L1").assigned_user_id is None  # back in the queue
        mail = s.scalars(select(OutboundEmail).where(OutboundEmail.purpose == "account_deleted")).one()
        assert mail.to_address == "ravi@example.com"
    assert AuditAction.ACCOUNT_DELETED in actions()
    admin = sign_in(client, user.email)
    assert "ravi@example.com" not in {m["email"] for m in client.get("/api/team", headers=admin).json()}
    # the address is free again: the person can be invited back
    r = client.post(
        "/api/team", json={"email": "ravi@example.com", "name": "Ravi", "method": "password"}, headers=admin
    )
    assert r.status_code == 201, r.text


def test_the_only_admin_cant_delete_their_account(client: TestClient, user) -> None:  # noqa: ANN001
    r = client.post(
        "/api/auth/me/delete",
        json={"password": TEST_PASSWORD, "confirm": "DELETE"},
        headers=sign_in(client, user.email),
    )
    assert r.status_code == 422 and "only admin" in r.text


def test_an_admin_deletes_someones_account(client: TestClient, user, salesperson) -> None:  # noqa: ANN001
    ravi = sign_in(client, salesperson.email)
    admin = sign_in(client, user.email)
    assert client.delete(f"/api/team/{user.user_id}", headers=admin).status_code == 422  # not yourself
    assert client.delete(f"/api/team/{salesperson.user_id}", headers=admin).status_code == 204
    assert client.get("/api/auth/me", headers=ravi).status_code == 401
    assert (
        client.delete(f"/api/team/{salesperson.user_id}", headers=admin).status_code == 422
    )  # already deleted
    assert salesperson.user_id not in {m["user_id"] for m in client.get("/api/team", headers=admin).json()}
    with session_scope() as s:
        entry = s.scalars(select(AuditEvent).where(AuditEvent.action == AuditAction.USER_DELETED)).one()
        assert entry.detail["name"] == "Ravi"
        mail = s.scalars(select(OutboundEmail).where(OutboundEmail.purpose == "account_deleted")).one()
        assert "Your admin deleted" in mail.body_text


def test_the_business_export_has_every_table_and_no_secrets(client: TestClient, user, salesperson) -> None:  # noqa: ANN001
    with session_scope() as s:
        s.add(Lead(business_id=user.business_id, name="Meena", contact_phone="+919800000001"))
    other = register_business("other@shop.in", business_name="Other shop")
    with session_scope() as s:
        s.add(Lead(business_id=other.business_id, name="Not ours", contact_phone="+919800000009"))
    admin = sign_in(client, user.email)
    r = client.get("/api/export/business", headers=admin)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    assert {"leads.csv", "messages.csv", "users.csv", "audit_log.csv", "products.csv", "README.txt"} <= names
    leads = list(csv.DictReader(io.StringIO(z.read("leads.csv").decode("utf-8-sig"))))
    assert [row["name"] for row in leads] == ["Meena"]  # never another business's data
    users = z.read("users.csv").decode("utf-8-sig")
    assert "password_hash" not in users and "ravi@example.com" in users
    assert AuditAction.BUSINESS_EXPORTED in actions()
    assert client.get("/api/export/business", headers=sign_in(client, salesperson.email)).status_code == 403


# ============================================================ error tracking (D-079)


def _boom(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ops.health import SystemHealth

    def broken(self, full=True):  # noqa: ANN001, ANN202, ARG001
        raise RuntimeError("disk said no for 3f2a9c1e4b5d6f70 at 12:31")

    monkeypatch.setattr(SystemHealth, "report", broken)


def _flush() -> list[tuple[ErrorGroup, str]]:
    with session_scope() as s:
        news = tracking.TRACKER.flush(s)
        return [(g.group_id, why) for g, why in news]  # type: ignore[misc]


def test_server_errors_are_grouped_with_where_and_who(client: TestClient, user, monkeypatch) -> None:  # noqa: ANN001
    h = sign_in(client, user.email)
    _boom(monkeypatch)
    for _ in range(3):
        r = client.get("/api/overview", headers=h)
        assert r.status_code == 500 and r.json()["trace_id"]
    with session_scope() as s:
        record_monitoring(s)
    with session_scope() as s:
        group = s.scalars(select(ErrorGroup)).one()
        assert (group.source, group.kind, group.count) == ("server", "RuntimeError", 3)
        assert group.location == "app/api/overview.py in overview" or group.location.startswith("app/")
        assert group.users == [user.user_id]
        events = s.scalars(select(ErrorEvent)).all()
        assert {e.where for e in events} == {"GET /api/overview"}
        assert "Traceback" in events[0].detail
        # a new kind of error alerts the admins, once
        alerts = s.scalars(select(Notification).where(Notification.kind == NotificationKind.SYSTEM)).all()
        assert len(alerts) == 1 and "New error: RuntimeError" in alerts[0].title


def test_resolve_ignore_and_a_regression(client: TestClient, user, monkeypatch) -> None:  # noqa: ANN001
    admin = sign_in(client, user.email)
    _boom(monkeypatch)
    client.get("/api/overview", headers=admin)
    listed = client.get("/api/system/errors", headers=admin).json()
    assert listed["counts"]["open"] == 1 and listed["last_24h"] == 1
    gid = listed["groups"][0]["group_id"]
    detail = client.get(f"/api/system/errors/{gid}", headers=admin).json()
    assert detail["events"][0]["user_name"] and detail["events"][0]["where"] == "GET /api/overview"
    r = client.patch(f"/api/system/errors/{gid}", json={"status": "resolved"}, headers=admin)
    assert r.json()["status"] == "resolved" and r.json()["resolved_by"]
    assert client.get("/api/system/errors", headers=admin).json()["counts"]["open"] == 0
    client.get("/api/overview", headers=admin)  # it happens again
    g = client.get(f"/api/system/errors/{gid}", headers=admin).json()
    assert g["status"] == "open" and g["regressed_at"] and g["count"] == 2
    client.patch(f"/api/system/errors/{gid}", json={"status": "ignored"}, headers=admin)
    assert AuditAction.ERROR_STATUS_CHANGED in actions()
    sales = sign_in(client, add_member(user.business_id, "s@example.com").email)
    assert (
        client.patch(f"/api/system/errors/{gid}", json={"status": "open"}, headers=sales).status_code == 403
    )


def test_errors_logged_by_the_worker_are_tracked_too() -> None:
    log = logging.getLogger("app.worker.processor")
    try:
        raise ValueError("handler blew up on lead 42")
    except ValueError:
        log.exception("event handler failed")
    logging.getLogger("app.ops.offsite").error("off-site backup failed: bucket %s", "x-17")
    with session_scope() as s:
        tracking.TRACKER.flush(s)
    with session_scope() as s:
        groups = {g.source: g for g in s.scalars(select(ErrorGroup))}
    assert groups["worker"].kind == "ValueError" and groups["worker"].message == "handler blew up on lead 42"
    assert groups["server"].kind.startswith("Logged error")


def test_dashboard_errors_are_grouped_and_noise_dropped(client: TestClient, user) -> None:  # noqa: ANN001
    h = sign_in(client, user.email)
    stack = "TypeError: x is undefined\n    at Lt (https://desk.example.in/assets/index-AbC123xy.js:41:1022)"
    for page in (
        "/leads/3f2a9c1e-4b5d-4f70-8a9b-0c1d2e3f4a5b",
        "/leads/9f2a9c1e-4b5d-4f70-8a9b-0c1d2e3f4a5b",
    ):
        r = client.post(
            "/api/client-errors",
            json={"kind": "TypeError", "message": "x is undefined", "stack": stack, "page": page},
            headers=h,
        )
        assert r.status_code == 202 and r.json() == {"accepted": True}
    noise = client.post(
        "/api/client-errors",
        json={"message": "ResizeObserver loop completed with undelivered notifications."},
    )
    assert noise.json() == {"accepted": False}
    anonymous = client.post("/api/client-errors", json={"kind": "Error", "message": "login page broke"})
    assert anonymous.status_code == 202
    _flush()
    with session_scope() as s:
        groups = s.scalars(select(ErrorGroup).where(ErrorGroup.source == "browser")).all()
        by_msg = {g.message: g for g in groups}
        assert (
            by_msg["x is undefined"].count == 2
            and by_msg["x is undefined"].location == "at Lt (/assets/index.js"
        )
        assert by_msg["x is undefined"].users == [user.user_id]
        wheres = {
            e.where
            for e in s.scalars(
                select(ErrorEvent).where(ErrorEvent.group_id == by_msg["x is undefined"].group_id)
            )
        }
        assert wheres == {"/leads/:id"}  # no customer IDs


def test_occurrences_are_capped_and_old_closed_groups_forgotten(user) -> None:  # noqa: ANN001
    for _ in range(tracking.KEEP_EVENTS + 10):
        tracking.TRACKER.add(
            tracking.Occurrence(source="server", kind="KeyError", message="m", location="app/x.py in f")
        )
    _flush()
    with session_scope() as s:
        group = s.scalars(select(ErrorGroup)).one()
        assert group.count == tracking.KEEP_EVENTS + 10
        assert s.scalar(select(func.count()).select_from(ErrorEvent)) == tracking.KEEP_EVENTS
        group.status = "resolved"
        group.last_seen_at = utcnow() - timedelta(days=100)
    with session_scope() as s:
        tracking.prune(s)
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(ErrorGroup)) == 0


def test_long_stacks_keep_their_start_and_end() -> None:
    text = "Traceback (most recent call last):\n" + "x" * 20_000 + "\nRuntimeError: the end"
    clipped = tracking._clip(text)
    assert len(clipped) < tracking.MAX_DETAIL + 100
    assert clipped.startswith("Traceback") and clipped.endswith("RuntimeError: the end")


def test_messages_are_grouped_without_their_numbers() -> None:
    a = tracking.Occurrence(
        source="server",
        kind="Logged",
        message="Lead 3f2a9c1e-4b5d-4f70-8a9b-0c1d2e3f4a5b failed after 3 tries",
        location="",
    )
    b = tracking.Occurrence(
        source="server",
        kind="Logged",
        message="Lead 0b2a9c1e-4b5d-4f70-8a9b-0c1d2e3f4a5c failed after 5 tries",
        location="",
    )
    assert a.fingerprint == b.fingerprint


# ============================================================ performance (D-080)


def test_histogram_percentiles() -> None:
    s = perf.Stats()
    for ms in [8] * 90 + [400] * 9 + [9000]:
        s.add(ms)
    assert s.percentile(50) == 10 and s.percentile(95) == 500 and s.percentile(99) == 500
    assert s.percentile(100) == 10_000 and s.summary()["max"] == 9000
    assert perf.Stats().percentile(95) is None


def test_requests_are_timed_by_route(client: TestClient, user) -> None:  # noqa: ANN001
    admin = sign_in(client, user.email)
    with session_scope() as s:
        s.add(Lead(business_id=user.business_id, lead_id="L1", name="Kiran"))
    for _ in range(3):
        client.get("/api/leads/L1", headers=admin)
    client.get("/api/leads/nope", headers=admin)
    data = client.get("/api/system/performance?hours=1", headers=admin).json()
    routes = {r["name"]: r for r in data["routes"]}
    assert routes["GET /api/leads/{lead_id}"]["count"] == 4
    assert data["http"]["count"] >= 5 and data["series"]
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(PerfBucket).where(PerfBucket.kind == "http")) >= 2


def test_page_load_measures_from_browsers(client: TestClient, user) -> None:  # noqa: ANN001
    for lcp, cls in ((1800, 0.02), (2100, 0.31), (2300, 0.3)):
        r = client.post(
            "/api/client-metrics",
            json={
                "page": "/leads/3f2a9c1e-4b5d-4f70-8a9b-0c1d2e3f4a5b",
                "vitals": {"LCP": lcp, "CLS": cls, "XYZ": 5},
            },
        )
        assert r.status_code == 204
    client.post(
        "/api/client-metrics", json={"page": "/", "vitals": {"LCP": -5, "INP": 999999}}
    )  # out of range: dropped
    data = client.get("/api/system/performance?hours=1", headers=sign_in(client, user.email)).json()
    vitals = {v["name"]: v for v in data["vitals"]}
    assert vitals["LCP"]["count"] == 3 and vitals["LCP"]["rating"] == "good"
    assert vitals["CLS"]["rating"] == "poor" and vitals["CLS"]["worst_pages"][0]["page"] == "/leads/:id"
    assert vitals["INP"]["count"] == 0


def test_minute_timings_roll_up_into_hours(user) -> None:  # noqa: ANN001
    old = (utcnow() - timedelta(days=3)).replace(minute=5, second=0, microsecond=0)
    for minute in range(3):
        perf.RECORDER.observe(
            "http", "GET /api/leads", 100 + minute, at=(old + timedelta(minutes=minute)).timestamp()
        )
    with session_scope() as s:
        perf.flush(s)
    with session_scope() as s:
        assert perf.rollup(s) == 3
    with session_scope() as s:
        rows = s.scalars(select(PerfBucket)).all()
        assert [(r.span, r.count) for r in rows] == [(perf.HOUR, 3)]


def test_admins_are_told_when_answers_are_slow_or_messages_wait(user) -> None:  # noqa: ANN001
    for _ in range(40):
        perf.RECORDER.observe("http", "GET /api/leads", 4000)
    with session_scope() as s:
        s.add(InboundEvent(platform_event_id="x:1", business_id=user.business_id, endpoint="whatsapp", event_type="whatsapp.message",
                           payload={}, trace_id="t1", status=EventStatus.PENDING, received_at=utcnow() - timedelta(minutes=12)))  # fmt: skip
    OpsJobs().perf_alerts()
    with session_scope() as s:
        titles = {
            n.title
            for n in s.scalars(select(Notification).where(Notification.kind == NotificationKind.SYSTEM))
        }
    assert any("slow" in t for t in titles) and any("waiting" in t for t in titles)


def test_metrics_for_prometheus(client: TestClient, env) -> None:  # noqa: ANN001
    assert client.get("/metrics").status_code == 404  # off without a token
    env(METRICS_TOKEN="m" * 32)
    client.get("/api/health")
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    r = client.get("/metrics", headers={"Authorization": "Bearer " + "m" * 32})
    assert r.status_code == 200
    assert 'leaddesk_duration_seconds_bucket{kind="http",name="GET /api/health",le="0.005"}' in r.text
    assert "leaddesk_open_errors 0" in r.text and "leaddesk_up 1" in r.text


# ============================================================ overview (D-081)


def test_the_overview_says_what_needs_attention(client: TestClient, user, salesperson) -> None:  # noqa: ANN001
    with session_scope() as s:
        s.add(Lead(business_id=user.business_id, name="Waiting", created_at=utcnow() - timedelta(hours=2)))
        s.add(Lead(business_id=user.business_id, name="Hot one", status="hot"))
    sign_in(client, salesperson.email)
    d = client.get("/api/overview", headers=sign_in(client, user.email)).json()
    assert d["leads"]["unassigned"] == 2 and d["leads"]["oldest_unassigned_minutes"] >= 119
    assert d["today"]["new_leads"] >= 1
    texts = " ".join(a["text"] for a in d["attention"])
    assert "waiting for an owner" in texts and "hot lead" in texts
    ravi = next(t for t in d["team"] if t["user_id"] == salesperson.user_id)
    assert ravi["active_now"] is True and ravi["limit"] == 15
    assert d["system"]["status"] in ("ok", "degraded")


# ============================================================ staging (D-082)


def test_staging_is_marked_and_hidden_from_search_engines() -> None:
    assert headers_for("/", "https", 200, staging=True)["X-Robots-Tag"] == "noindex, nofollow"
    assert "X-Robots-Tag" not in headers_for("/", "https", 200)
    s = Settings(
        app_env="staging", meta_api_mode="live", meta_app_secret="x" * 32, meta_verify_token="y" * 32
    )
    assert any(f.key == "META_API_MODE" and f.level == "error" for f in config_check.findings(s))
    assert s.production_like
    assert outbox.mailbox_enabled(Settings(app_env="staging")) is False  # never on by default there
    assert outbox.mailbox_enabled(Settings(app_env="staging", test_mailbox=True)) is True


def test_health_says_the_environment_and_commit(client: TestClient, env) -> None:  # noqa: ANN001
    env(GIT_COMMIT="3f2a9c1e4b5d6f7081928374")
    body = client.get("/api/health").json()
    assert body["env"] == "test" and body["commit"] == "3f2a9c1e4b5d"


def test_the_staging_copy_is_anonymised(user, salesperson, db_url: str, tmp_path: Path) -> None:  # noqa: ANN001
    from app.auth.security import hash_password
    from scripts.staging_refresh import anonymise

    with session_scope() as s:
        lead = Lead(business_id=user.business_id, name="Meena Iyer", contact_phone="+919845012345", contact_email="meena@gmail.com",
                    qualify_slots={"city": "Chennai", "product": "air fryer"}, conversation_summary="Meena wants an air fryer")  # fmt: skip
        s.add(lead)
        s.flush()
        s.add(Message(business_id=user.business_id, lead_id=lead.lead_id, channel="whatsapp", direction="inbound", sender="lead",
                      text="Hi, I am Meena from Chennai"))  # fmt: skip
        s.add(InboundEvent(platform_event_id="wa:1", business_id=user.business_id, endpoint="whatsapp",
                           event_type="whatsapp.message", payload={"from": "919845012345"}, trace_id="t2"))  # fmt: skip
    copy = tmp_path / "copy.db"
    src, dst = sqlite3.connect(db_url.removeprefix("sqlite:///")), sqlite3.connect(copy)
    src.backup(dst)  # like the server's own backups (the live file may still have data in its WAL)
    src.close()
    dst.close()
    done = anonymise(copy, hash_password("staging only passphrase"))
    assert done["customers"] == 1 and done["audit_log"] >= 1
    con = sqlite3.connect(copy)
    name, phone, email, slots, summary = con.execute(
        "select name, contact_phone, contact_email, qualify_slots, conversation_summary from leads"
    ).fetchone()
    assert (name, phone, email) == ("Customer 1", "+910000000001", "customer1@example.invalid")
    assert json.loads(slots) == {"product": "air fryer"} and "Meena" not in summary
    assert con.execute("select text from messages").fetchone()[0] == "[inbound message, 27 characters]"
    assert con.execute("select count(*) from inbound_events").fetchone()[0] == 0
    assert con.execute("select count(*) from audit_log").fetchone()[0] == 0
    hashes = [r[0] for r in con.execute("select password_hash from users")]
    assert all(verify_password("staging only passphrase", h) for h in hashes)
    triggers = {r[0] for r in con.execute("select name from sqlite_master where type='trigger'")}
    assert {"audit_log_no_delete", "audit_log_sealed_is_final"} <= triggers  # the protection is back
    con.close()


def test_the_staging_refresh_refuses_on_production(env, tmp_path: Path, capsys) -> None:  # noqa: ANN001
    from scripts import staging_refresh

    env(APP_ENV="production")
    assert staging_refresh.main([str(tmp_path / "x.db"), "--password", "staging only passphrase"]) == 2
    assert "production server" in capsys.readouterr().err


# ============================================================ schema step-back (D-083)


def test_schema_version_and_downgrade(db_url: str, capsys) -> None:  # noqa: ANN001
    from scripts import schema

    assert schema.current() == "0014"
    assert schema.main(["downgrade", "0013"]) == 0
    assert schema.current() == "0013"
    con = sqlite3.connect(db_url.removeprefix("sqlite:///"))
    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert "user_sessions" not in tables and "users" in tables
    con.close()
    assert schema.main(["downgrade", "0014"]) == 2  # newer than the database: nothing to undo
    assert schema.main(["downgrade", "abc"]) == 2
    capsys.readouterr()
