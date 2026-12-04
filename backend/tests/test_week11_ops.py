"""Week 11: running in production - security headers, size limits, start-up checks,
encrypted off-site backups, system alerts, monitoring and data retention (D-058 - D-061)."""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app import backup
from app.config import get_settings
from app.db.base import utcnow
from app.db.enums import NotificationKind
from app.db.models import AuditEvent, InboundEvent, Lead, Message, Notification
from app.db.session import get_engine, session_scope
from app.ops import config_check, crypto, offsite, retention, status
from app.ops.alerts import system_alert
from app.ops.jobs import OpsJobs
from app.services.audit_chain import seal_all
from scripts import backup as backup_cli
from scripts import bootstrap
from tests.conftest import signed_post

KEY = crypto.new_key()


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Iterator:  # noqa: ANN001
    def set_(**values: str) -> None:
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield set_
    get_settings.cache_clear()


@pytest.fixture
def folder(env, tmp_path: Path) -> Path:  # noqa: ANN001
    target = tmp_path / "usb-drive"
    target.mkdir()
    env(OFFSITE_BACKUP="folder", OFFSITE_BACKUP_DIR=str(target), BACKUP_ENCRYPTION_KEY=KEY)
    return target


def _sql(statement: str) -> None:
    with get_engine().begin() as c:
        c.execute(text(statement))


def _system_alerts(business_id: str) -> list[Notification]:
    with session_scope() as s:
        rows = s.scalars(
            select(Notification).where(
                Notification.business_id == business_id, Notification.kind == NotificationKind.SYSTEM
            )
        ).all()
        s.expunge_all()
        return list(rows)


# ------------------------------------------------------------------ HTTP hardening


def test_security_headers_on_every_answer(client: TestClient, user) -> None:  # noqa: ANN001
    for path in ("/api/health", "/api/leads", "/does-not-exist"):
        h = client.get(path).headers
        assert "script-src 'self'" in h["Content-Security-Policy"], path
        assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
        assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY"
        assert h["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert "Strict-Transport-Security" not in h  # plain http: HSTS would be ignored anyway
    assert client.get("/api/health").headers["Cache-Control"] == "no-store"
    # Over HTTPS (behind Caddy, X-Forwarded-Proto becomes the scheme) browsers are told to stay on it.
    https = TestClient(client.app, base_url="https://testserver")
    assert https.get("/api/health").headers["Strict-Transport-Security"] == "max-age=31536000"
    # The API docs load from a CDN: no CSP there (and they are off in production, below).
    assert "Content-Security-Policy" not in client.get("/docs").headers


def test_production_hides_api_docs_and_dev_origins(env) -> None:  # noqa: ANN001
    from app.main import create_app

    env(APP_ENV="production")
    with TestClient(create_app()) as c:
        assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404
        pre = c.options(
            "/api/health",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
        )
        assert "access-control-allow-origin" not in pre.headers
    env(APP_ENV="test", API_DOCS="false")
    with TestClient(create_app()) as c:
        assert c.get("/docs").status_code == 404


def test_oversized_requests_are_refused_before_reading(client: TestClient, user, env) -> None:  # noqa: ANN001
    big = b"{" + b" " * (6 * 1024 * 1024) + b"}"
    resp = client.post("/webhooks/whatsapp", content=big, headers={"Content-Type": "application/json"})
    assert resp.status_code == 413 and "limit is 5 MB" in resp.json()["detail"]

    def chunks() -> Iterator[bytes]:  # no Content-Length: counted as it arrives
        for _ in range(7):
            yield b" " * (1024 * 1024)

    resp = client.post("/webhooks/whatsapp", content=chunks(), headers={"Content-Type": "application/json"})
    assert resp.status_code == 413
    # Normal requests are untouched.
    assert (
        signed_post(
            client, "/webhooks/whatsapp", {"object": "whatsapp_business_account", "entry": []}
        ).status_code
        == 200
    )


# ------------------------------------------------------------------ start-up checks


def test_unsafe_production_configuration_refuses_to_start(env, capsys) -> None:  # noqa: ANN001
    env(JWT_SECRET="x" * 40, META_VERIFY_SIGNATURES="false")
    assert bootstrap.main([]) == 2
    assert "cannot start: META_VERIFY_SIGNATURES is false" in capsys.readouterr().out

    env(
        META_VERIFY_SIGNATURES="true", META_API_MODE="live", META_APP_SECRET="real-secret-1234",
        META_VERIFY_TOKEN="short",
    )  # fmt: skip
    assert bootstrap.main([]) == 2
    assert "META_VERIFY_TOKEN is the default" in capsys.readouterr().out

    env(META_API_MODE="fake", OFFSITE_BACKUP="s3")
    assert bootstrap.main([]) == 2
    out = capsys.readouterr().out
    assert "BACKUP_ENCRYPTION_KEY is not set" in out and "needs S3_BUCKET" in out

    env(OFFSITE_BACKUP="off")
    assert bootstrap.main([]) == 0
    out = capsys.readouterr().out
    assert "warning: Backups stay on this machine only" in out and "warning: Test mode" in out


def test_findings_for_a_ready_installation(env, tmp_path: Path) -> None:  # noqa: ANN001
    env(
        JWT_SECRET="x" * 40, APP_ENV="production", META_API_MODE="live", META_APP_SECRET="s" * 32,
        META_VERIFY_TOKEN="v" * 24, WHATSAPP_ACCESS_TOKEN="t", WHATSAPP_PHONE_NUMBER_ID="1",
        LLM_PROVIDER="ollama", DASHBOARD_URL="https://desk.shop.in", OFFSITE_BACKUP="folder",
        OFFSITE_BACKUP_DIR=str(tmp_path), BACKUP_ENCRYPTION_KEY=KEY, ALERTS_MODE="live",
        HEALTHCHECK_PING_URL="https://hc-ping.com/abc", SMTP_HOST="smtp.shop.in", EMAIL_FROM="desk@shop.in",
    )  # fmt: skip
    assert config_check.findings(get_settings()) == []


# ------------------------------------------------------------------ encryption


@pytest.mark.parametrize("size", [0, 10, 1024 * 1024, 2 * 1024 * 1024 + 5])
def test_encryption_round_trip(size: int) -> None:
    key = crypto.parse_key(KEY)
    plain = bytes(range(256)) * (size // 256) + b"x" * (size % 256)
    sealed = io.BytesIO()
    crypto.encrypt_stream(io.BytesIO(plain), sealed, key)
    assert plain[:64] not in sealed.getvalue() or size == 0
    out = io.BytesIO()
    crypto.decrypt_stream(io.BytesIO(sealed.getvalue()), out, key)
    assert out.getvalue() == plain


def test_changed_cut_short_or_wrong_key_never_decrypts() -> None:
    key = crypto.parse_key(KEY)
    plain = b"a" * (2 * crypto.CHUNK + 100)  # three chunks
    buf = io.BytesIO()
    crypto.encrypt_stream(io.BytesIO(plain), buf, key)
    sealed = buf.getvalue()
    chunk_len = 4 + crypto.CHUNK + crypto.TAG

    def fails(data: bytes, k: bytes = key) -> str:
        with pytest.raises(crypto.BackupCryptoError) as err:
            crypto.decrypt_stream(io.BytesIO(data), io.BytesIO(), k)
        return str(err.value)

    flipped = bytearray(sealed)
    flipped[crypto.HEADER_LEN + 50] ^= 1
    assert "changed" in fails(bytes(flipped))
    assert "changed, cut short" in fails(sealed[: crypto.HEADER_LEN + 2 * chunk_len])  # last chunk removed
    assert "incomplete" in fails(sealed[:-10])
    assert "changed" in fails(sealed + sealed[crypto.HEADER_LEN :])  # chunks appended
    assert "key is wrong" in fails(sealed, crypto.parse_key(crypto.new_key()))
    assert "not an encrypted backup" in fails(b"SQLite format 3\x00")
    with pytest.raises(crypto.BackupCryptoError, match="32 bytes"):
        crypto.parse_key("c2hvcnQ")


# ------------------------------------------------------------------ off-site copies


def test_folder_copy_is_encrypted_checked_pruned_and_restorable(user, folder: Path, env) -> None:  # noqa: ANN001
    with session_scope() as s:
        s.add(Lead(business_id=user.business_id, name="Kiran", lead_id="L1"))
    seal_all()
    env(OFFSITE_BACKUP_KEEP="2")
    names = []
    for day in range(3):
        info = backup.backup_now(now=datetime(2026, 12, 1 + day, 1, 0, tzinfo=UTC))
        with session_scope() as s:
            result = offsite.run(s)
            assert offsite.run(s) == result  # already copied: nothing more to do
        names.append(result["name"])
        assert result["ok"] and result["target"].startswith("folder ")
    copies = sorted(p.name for p in (folder / "backups").iterdir())
    assert copies == ["app-20261202-010000.db.enc", "app-20261203-010000.db.enc"]  # the newest 2
    raw = (folder / "backups" / copies[-1]).read_bytes()
    assert raw.startswith(b"LDBK1") and b"SQLite format" not in raw and b"Kiran" not in raw
    fp = json.loads(sorted((folder / "fingerprints").iterdir())[-1].read_text())
    assert (
        fp["backup"] == names[-1]
        and fp["audit"][0]["head_seq"] >= 1
        and len(fp["audit"][0]["head_hash"]) == 64
    )

    # Restore drill: fetch into an empty backups folder, decrypt, check, then restore.
    restore_dir = folder.parent / "restore-here"
    local = offsite.fetch("app-20261203-010000.db", restore_dir)
    assert local.name == info.path.name
    backup.check(local)
    with session_scope() as s:
        s.get(Lead, "L1").name = "changed after the backup"
    from app.db.session import init_engine

    get_engine().dispose()  # "server stopped"
    backup.restore(local)
    init_engine(get_settings().database_url)
    with session_scope() as s:
        assert s.get(Lead, "L1").name == "Kiran"


def test_s3_compatible_storage(user, env, tmp_path: Path) -> None:  # noqa: ANN001
    moto = pytest.importorskip("moto")
    import boto3

    with moto.mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="shop-backups")
        env(
            OFFSITE_BACKUP="s3", S3_BUCKET="shop-backups", S3_REGION="us-east-1", S3_PREFIX="desk",
            S3_ACCESS_KEY_ID="test", S3_SECRET_ACCESS_KEY="test", BACKUP_ENCRYPTION_KEY=KEY,
        )  # fmt: skip
        backup.backup_now()
        with session_scope() as s:
            result = offsite.run(s)
        keys = [
            o["Key"]
            for o in boto3.client("s3", region_name="us-east-1").list_objects_v2(Bucket="shop-backups")[
                "Contents"
            ]
        ]
        assert result["name"] in [k.removeprefix("desk/") for k in keys]
        assert any(k.startswith("desk/fingerprints/") for k in keys)
        local = offsite.fetch(result["name"], tmp_path / "fetched")
        backup.check(local)
        assert backup_cli.main(["offsite-list"]) == 0


def test_failing_copy_alerts_admins_once_a_day_and_shows_on_system_page(
    client: TestClient, user, auth_headers: dict, folder: Path
) -> None:  # noqa: ANN001
    backup.backup_now()
    jobs = OpsJobs()
    jobs.offsite_backup()  # works
    folder.rename(folder.with_name("unplugged"))  # the USB drive was removed
    backup.backup_now(now=utcnow() + timedelta(seconds=5))
    jobs.offsite_backup()
    jobs.offsite_backup()
    alerts = _system_alerts(user.business_id)
    assert len(alerts) == 1 and alerts[0].title == "⚙️ Off-site backup failed"
    assert "does not exist (is the drive connected?)" in alerts[0].body and alerts[0].lead_id is None
    page = client.get("/api/system/status", headers=auth_headers).json()
    check = next(c for c in page["checks"] if c["key"] == "offsite")
    assert check["status"] == "bad" and "Last good copy just now" in check["detail"]


def test_backup_command_line(user, folder: Path, capsys, tmp_path: Path) -> None:  # noqa: ANN001
    assert backup_cli.main(["keygen"]) == 0
    assert "BACKUP_ENCRYPTION_KEY=" in capsys.readouterr().out
    assert backup_cli.main(["offsite"]) == 0
    assert "Copied off the machine as backups/app-" in capsys.readouterr().out
    assert backup_cli.main(["offsite-list"]) == 0
    name = capsys.readouterr().out.split()[-1]
    sealed = folder / "backups" / name
    assert backup_cli.main(["decrypt", str(sealed), str(tmp_path / "plain.db")]) == 0
    backup.check(tmp_path / "plain.db")
    assert backup_cli.main(["offsite-fetch", "nope.db"]) == 1
    assert "no off-site copy called backups/nope.db.enc" in capsys.readouterr().err


# ------------------------------------------------------------------ system alerts and monitoring


def test_system_alerts_go_to_admins_only(
    client: TestClient, user, salesperson, auth_headers, sales_headers
) -> None:  # noqa: ANN001
    from app.alerts.notify import deliver_notifications
    from app.db.models import NotificationDelivery

    with session_scope() as s:
        system_alert(s, "test", "Disk nearly full", "1 GB left")
        assert system_alert(s, "test", "Disk nearly full", "again") == []  # once a day per topic
    deliver_notifications()
    with session_scope() as s:
        to = s.scalars(select(NotificationDelivery.address)).all()
    assert to == ["owner@example.com"]  # the admin, by email; not the salesperson
    admin = client.get("/api/notifications", headers=auth_headers).json()
    assert [n["title"] for n in admin] == ["⚙️ Disk nearly full"]
    assert client.get("/api/notifications", headers=sales_headers).json() == []


def test_repeated_errors_alert_the_admins_hourly(user) -> None:  # noqa: ANN001
    log = logging.getLogger("app.something")
    for i in range(4):
        log.error("could not reach +919876543210 attempt %s", i)
    jobs = OpsJobs()
    jobs.error_alerts()
    assert _system_alerts(user.business_id) == []
    log.error("one more")
    jobs.error_alerts()
    jobs.error_alerts()
    (alert,) = _system_alerts(user.business_id)
    assert alert.title == "⚙️ 5 errors in the last 15 minutes"
    assert "one more" in alert.body and "9876543210" not in alert.body  # phone numbers masked


class _Stuck:
    seconds_since_loop = 9999.0


def test_uptime_ping_only_while_healthy(user, env) -> None:  # noqa: ANN001
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200)

    env(HEALTHCHECK_PING_URL="https://hc-ping.com/abc")
    OpsJobs(transport=httpx.MockTransport(handler)).uptime_ping()
    assert calls == ["https://hc-ping.com/abc"]
    OpsJobs(worker=_Stuck(), transport=httpx.MockTransport(handler)).uptime_ping()
    assert len(calls) == 1  # stuck worker: silence, so the monitor raises the alarm
    OpsJobs(transport=httpx.MockTransport(lambda r: httpx.Response(500))).uptime_ping()
    with session_scope() as s:
        last = status.read(s, "uptime_ping")
    assert last["ok"] is False and "500" in last["error"]


def test_health_is_503_when_the_worker_is_stuck(client: TestClient, user, auth_headers) -> None:  # noqa: ANN001
    assert client.get("/api/health").json()["worker"] == "off"
    client.app.state.worker = _Stuck()
    try:
        resp = client.get("/api/health")
        assert resp.status_code == 503 and resp.json()["status"] == "down"
        page = client.get("/api/system/status", headers=auth_headers).json()
        worker = next(c for c in page["checks"] if c["key"] == "worker")
        assert worker["status"] == "bad" and "Restart the server" in worker["detail"]
    finally:
        client.app.state.worker = None


def test_system_page_lists_checks_setup_and_errors(client: TestClient, user, auth_headers) -> None:  # noqa: ANN001
    logging.getLogger("app.test").error("sending failed for owner@example.com")
    page = client.get("/api/system/status?deep=true", headers=auth_headers).json()
    keys = [c["key"] for c in page["checks"]]
    assert keys == [
        "database",
        "worker",
        "waiting",
        "failures",
        "backup",
        "offsite",
        "uptime",
        "disk",
        "errors",
        "model",
    ]
    assert page["errors"][0]["message"] == "sending failed for o***@example.com"
    assert any(f["key"] == "OFFSITE_BACKUP" and f["level"] == "warning" for f in page["setup"])
    assert page["checks"][-1]["detail"].startswith("Test model")


def test_worker_heartbeat_moves_with_each_event(user) -> None:  # noqa: ANN001
    from app.worker import heartbeat
    from app.worker.processor import process_pending

    with session_scope() as s:
        s.add(
            InboundEvent(
                platform_event_id="x:1", endpoint="/w", event_type="unknown", payload={}, trace_id="t"
            )
        )
    assert heartbeat.seconds_since() is None
    process_pending()
    assert heartbeat.seconds_since() is not None and heartbeat.seconds_since() < 5


def test_log_file_is_json_and_rotates(tmp_path: Path) -> None:
    from logging.handlers import RotatingFileHandler

    from app.logging_config import configure_logging

    path = tmp_path / "logs" / "server.log"
    root = logging.getLogger()
    saved, level = root.handlers[:], root.level
    try:
        configure_logging("INFO", json_output=False, log_file=str(path))
        logging.getLogger("app.x").info("hello %s", "+919811111111")
        handler = next(h for h in root.handlers if isinstance(h, RotatingFileHandler))
        assert handler.maxBytes == 10 * 1024 * 1024 and handler.backupCount == 5
        handler.flush()
        line = json.loads(path.read_text().splitlines()[-1])
        assert line["msg"] == "hello ***11"
    finally:
        for h in root.handlers:
            if isinstance(h, RotatingFileHandler):
                h.close()
        root.handlers[:], root.level = saved, level


# ------------------------------------------------------------------ audit log watch


def test_a_changed_audit_log_alerts_at_once_and_fingerprints_go_weekly(
    client: TestClient, user, auth_headers
) -> None:  # noqa: ANN001
    seal_all()
    jobs = OpsJobs()
    jobs.weekly_fingerprint()
    jobs.weekly_fingerprint()
    (fp,) = _system_alerts(user.business_id)
    with session_scope() as s:
        head = s.scalar(select(AuditEvent.entry_hash).order_by(AuditEvent.seq.desc()).limit(1))
    assert fp.title.startswith("⚙️ Weekly audit log fingerprint (entry #") and head in fp.body

    jobs.audit_check()
    assert len(_system_alerts(user.business_id)) == 1  # intact: nothing to say
    _sql("DROP TRIGGER audit_log_sealed_is_final")
    _sql("UPDATE audit_log SET actor = 'someone else' WHERE seq = 1")
    jobs.audit_check()
    alert = _system_alerts(user.business_id)[-1]
    assert alert.title == "⚙️ The audit log was changed outside the dashboard"
    assert "Entry #1 was changed after it was recorded." in alert.body


# ------------------------------------------------------------------ data retention


def _aged_leads(business_id: str) -> None:
    now = utcnow()
    with session_scope() as s:
        s.add_all([
            Lead(business_id=business_id, lead_id="OLD", name="Old Customer", contact_phone="+919800000001",
                 last_activity_at=now - timedelta(days=400), status="cold"),
            Lead(business_id=business_id, lead_id="BOUGHT", name="Old Buyer", contact_phone="+919800000002",
                 last_activity_at=now - timedelta(days=400), status="converted"),
            Lead(business_id=business_id, lead_id="RECENT", name="Recent", contact_phone="+919800000003",
                 last_activity_at=now - timedelta(days=30), status="warm"),
        ])  # fmt: skip
        s.add(Message(business_id=business_id, lead_id="OLD", channel="whatsapp", direction="inbound",
                      sender="lead", text="my address is 12 MG Road", delivery_status="received"))  # fmt: skip
        s.add_all([
            InboundEvent(platform_event_id="old", endpoint="/w", event_type="x", payload={"t": 1}, trace_id="t",
                         status="processed", business_id=business_id, received_at=now - timedelta(days=100)),
            InboundEvent(platform_event_id="old-waiting", endpoint="/w", event_type="x", payload={}, trace_id="t",
                         status="retry", business_id=business_id, received_at=now - timedelta(days=100)),
            InboundEvent(platform_event_id="new", endpoint="/w", event_type="x", payload={}, trace_id="t",
                         status="processed", business_id=business_id, received_at=now - timedelta(days=5)),
        ])  # fmt: skip


def test_retention_is_off_until_chosen(user) -> None:  # noqa: ANN001
    _aged_leads(user.business_id)
    totals = retention.run()
    assert totals == {"customers_erased": 0, "webhook_events_deleted": 1}  # raw webhooks: 90 days by default
    with session_scope() as s:
        assert s.get(Lead, "OLD").name == "Old Customer"
        assert {e.platform_event_id for e in s.scalars(select(InboundEvent))} == {"old-waiting", "new"}


def test_retention_erases_inactive_customers_but_keeps_buyers(client: TestClient, user, auth_headers) -> None:  # noqa: ANN001
    _aged_leads(user.business_id)
    bad = client.put("/api/settings/retention", headers=auth_headers, json={"erase_inactive_after_months": 1})
    assert bad.status_code == 422  # at least 3 months, so a typo can't empty the inbox
    policy = {"erase_inactive_after_months": 12, "keep_buyers": True, "webhook_events_days": 90}
    preview = client.post("/api/system/retention-preview", headers=auth_headers, json=policy).json()
    assert preview == {"customers_to_erase": 1, "webhook_events_to_delete": 1}
    assert client.put("/api/settings/retention", headers=auth_headers, json=policy).status_code == 200
    assert retention.run()["customers_erased"] == 1
    assert retention.run()["customers_erased"] == 0  # done is done
    with session_scope() as s:
        old = s.get(Lead, "OLD")
        assert old.erased_at and old.name is None and old.contact_phone is None and old.status == "cold"
        assert s.scalar(select(Message.text).where(Message.lead_id == "OLD")) != "my address is 12 MG Road"
        assert s.get(Lead, "BOUGHT").name == "Old Buyer" and s.get(Lead, "RECENT").name == "Recent"
        entry = s.scalar(select(AuditEvent).where(AuditEvent.action == "lead.erased"))
        assert (
            entry.actor == "system" and entry.detail["reason"] == "retention" and entry.detail["months"] == 12
        )
    entries = client.get("/api/audit?category=leads", headers=auth_headers).json()
    assert "no activity for 12 months" in entries[0]["summary"]

    policy["keep_buyers"] = False
    client.put("/api/settings/retention", headers=auth_headers, json=policy)
    assert retention.run()["customers_erased"] == 1


def test_retention_job_runs_once_a_day(user) -> None:  # noqa: ANN001
    jobs = OpsJobs()
    jobs.retention()
    with session_scope() as s:
        first = status.read(s, "retention")
    jobs.retention()
    with session_scope() as s:
        assert status.read(s, "retention") == first
        assert s.scalar(select(func.count()).select_from(Lead)) == 0


# ------------------------------------------------------------------ sign-out and passwords (ASVS)


def test_sign_out_ends_that_session_on_the_server(client: TestClient, user) -> None:  # noqa: ANN001
    from tests.conftest import login

    phone = login(client, user.email)
    laptop = login(client, user.email)
    assert client.post("/api/auth/logout", headers=phone).status_code == 204
    assert client.get("/api/auth/me", headers=phone).status_code == 401  # a copied token is now useless
    assert client.get("/api/auth/me", headers=laptop).status_code == 200  # other devices stay signed in
    assert client.post("/api/auth/logout", headers=phone).status_code == 401

    assert client.post("/api/auth/logout-everywhere", headers=laptop).status_code == 204
    assert client.get("/api/auth/me", headers=laptop).status_code == 401
    fresh = login(client, user.email)
    entries = client.get("/api/audit?category=sign_in", headers=fresh).json()
    assert any(e["summary"] == "owner@example.com signed out on all their devices" for e in entries)


def test_signed_out_tokens_are_forgotten_once_expired(user) -> None:  # noqa: ANN001
    from app.db.models import RevokedToken
    from app.services.auth import AuthService

    with session_scope() as s:
        s.add_all([
            RevokedToken(jti="old", user_id=user.user_id, expires_at=utcnow() - timedelta(minutes=1)),
            RevokedToken(jti="live", user_id=user.user_id, expires_at=utcnow() + timedelta(hours=3)),
        ])  # fmt: skip
    with session_scope() as s:
        assert AuthService(s).prune_revoked() == 1
        assert s.scalars(select(RevokedToken.jti)).all() == ["live"]


@pytest.mark.parametrize(
    ("password", "ok"),
    [("123123123123123", False), ("1122334455667788", False), ("qwertyuiopasdfghjkl", False),
     ("owner@example.com", False), ("owner", True), ("tiffin-mango-ladder", True)],
)  # fmt: skip
def test_common_passwords_and_your_email_are_refused(
    client: TestClient, user, password: str, ok: bool
) -> None:  # noqa: ANN001
    from tests.conftest import TEST_PASSWORD, login

    headers = login(client, user.email)
    resp = client.post(
        "/api/auth/password",
        headers=headers,
        json={"current_password": TEST_PASSWORD, "new_password": password},
    )
    if ok and len(password) >= 15:  # Week 13: 15 characters (NIST SP 800-63B-4)
        assert resp.status_code == 200, resp.text
    elif len(password) < 15:
        assert resp.status_code == 422
    else:
        assert resp.status_code == 422 and ("most common" in resp.text or "email" in resp.text), resp.text


# ------------------------------------------------------------------ answering customers in parallel (D-065)


def test_ordering_keys_follow_the_customer() -> None:
    from app.worker.processor import ordering_key

    wa = p_wa = {"message": {"from": "919800000001"}}
    assert ordering_key("whatsapp.message", wa) == ordering_key("whatsapp.message", p_wa) == "wa:919800000001"
    assert ordering_key("whatsapp.status", {"status": {"recipient_id": "919800000001"}}) == "wa:919800000001"
    dm = {"messaging": {"sender": {"id": "IG1"}, "recipient": {"id": "PAGE"}}}
    echo = {"messaging": {"sender": {"id": "PAGE"}, "recipient": {"id": "IG1"}}}
    assert ordering_key("instagram.message", dm) == ordering_key("instagram.message_echo", echo) == "dm:IG1"
    assert ordering_key("page.comment", {"comment": {"from": {"id": "F1"}}}) == "comment:F1"
    assert ordering_key("unknown", {"raw": 1}) != ordering_key("unknown", {"raw": 1})


def _slow_customers(
    client: TestClient, env, customers: int, each: int, delay: float, concurrency: int
) -> float:  # noqa: ANN001
    import time as _time

    from app.dev import payloads as pl
    from app.llm.factory import get_llm_client
    from app.worker.processor import run_once

    env(FAKE_LLM_DELAY_SECONDS=str(delay), WORKER_CONCURRENCY=str(concurrency), LLM_PROVIDER="fake")
    get_llm_client.cache_clear()
    for n in range(each):
        for c in range(customers):
            signed_post(
                client, "/webhooks/whatsapp", pl.whatsapp_text(f"91980000000{c}", f"air fryer price? {n}")
            )
    started = _time.monotonic()
    counts = run_once()
    assert counts["event_processed"] == customers * each, counts
    return _time.monotonic() - started


def test_customers_are_answered_in_parallel_each_in_order(client: TestClient, user, catalog, env) -> None:  # noqa: ANN001
    elapsed = _slow_customers(client, env, customers=4, each=2, delay=0.4, concurrency=4)
    assert elapsed < 8 * 0.4 * 0.75  # well under one-at-a-time (3.2 s)
    with session_scope() as s:
        leads = s.scalars(select(Lead)).all()
        assert len(leads) == 4  # no customer was captured twice
        for lead in leads:
            msgs = s.scalars(
                select(Message).where(Message.lead_id == lead.lead_id).order_by(Message.timestamp)
            ).all()
            inbound = [m.text for m in msgs if m.direction == "inbound"]
            assert inbound == ["air fryer price? 0", "air fryer price? 1"]  # in the order they wrote
            replies = [m for m in msgs if m.direction == "outbound" and m.sender == "agent"]
            assert len(replies) == 2 and all(r.delivery_status == "sent" for r in replies)


def test_each_reply_goes_out_without_waiting_for_the_batch(client: TestClient, user, catalog, env) -> None:  # noqa: ANN001
    _slow_customers(client, env, customers=3, each=1, delay=0.3, concurrency=1)
    with session_scope() as s:
        first_sent = min(
            m.sent_at
            for m in s.scalars(
                select(Message).where(Message.direction == "outbound", Message.sender == "agent")
            )
        )
        last_done = max(e.processed_at for e in s.scalars(select(InboundEvent)))
    assert first_sent < last_done  # the first customer did not wait for the third


def test_the_example_settings_file_loads() -> None:
    """deploy/install.sh copies backend/.env.example to backend/.env: it must start as it is."""
    from pydantic_settings import SettingsConfigDict

    from app.config import BACKEND_DIR, Settings

    class FromExample(Settings):
        model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env.example", extra="ignore")

    s = FromExample(_env_file=BACKEND_DIR / ".env.example")
    assert s.api_docs is None and s.offsite_backup == "off" and s.worker_concurrency == 1


def test_log_lines_with_emoji_survive_a_windows_code_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """On Windows, output redirected to a file uses cp1252, which has no emoji: an alert line
    ("🔥 Hot lead", "🙋 needs a person") raised "--- Logging error ---" and was dropped. Found by
    the Windows CI job. configure_logging now switches stdout and stderr to UTF-8."""
    import sys

    from app.logging_config import configure_logging

    raw = io.BytesIO()
    windows_out = io.TextIOWrapper(raw, encoding="cp1252", write_through=True)
    windows_err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", write_through=True)
    monkeypatch.setattr(sys, "stdout", windows_out)
    monkeypatch.setattr(sys, "stderr", windows_err)
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    try:
        configure_logging("INFO", json_output=False)
        logging.getLogger("app.alerts").warning("ALERT %s", "🙋 Asked for a person: मिक्सर")
        for h in root.handlers:
            h.flush()
    finally:
        root.handlers[:], _ = saved
        root.setLevel(saved[1])
    written = raw.getvalue().decode("utf-8")
    assert "🙋 Asked for a person: मिक्सर" in written
    assert "Logging error" not in windows_err.buffer.getvalue().decode("utf-8", "replace")
