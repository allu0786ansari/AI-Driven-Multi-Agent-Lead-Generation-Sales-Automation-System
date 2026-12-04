"""Week 13: accounts by email, password rules, email validation, rate limits, error handling,
the privacy notice and the customer's copy of their data (D-070 to D-074)."""

from __future__ import annotations

import re
import smtplib
from collections.abc import Iterator
from datetime import timedelta
from email.message import EmailMessage

import bcrypt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.auth.security import (
    hash_password,
    needs_rehash,
    password_problems,
    verify_password,
)
from app.config import get_settings
from app.db.base import utcnow
from app.db.models import AuditEvent, Lead, Message, OutboundEmail, User, UserToken
from app.db.session import session_scope
from app.domain.audit import AuditAction, describe
from app.domain.email import EmailProblem, suggest, validate_email
from app.mail import outbox
from app.mail.outbox import deliver_queued
from tests.conftest import TEST_PASSWORD, add_member, login, register_business

NEW_PASSWORD = "mango lassi on a sunday"


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Iterator:  # noqa: ANN001
    def set_(**values: str) -> None:
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield set_
    get_settings.cache_clear()


def mailbox(client: TestClient, to: str) -> list[dict]:
    deliver_queued()
    r = client.get("/api/mailbox", params={"to": to})
    assert r.status_code == 200, r.text
    return r.json()


def code_in(mail: dict) -> str:
    return re.search(r"(\d{3}) (\d{3})", mail["subject"] + mail["text"]).group(0).replace(" ", "")


def invite_secret(mail: dict) -> str:
    return re.search(r"/invite#([A-Za-z0-9_-]+)", mail["text"]).group(1)


def audit_actions() -> list[str]:
    with session_scope() as s:
        return list(s.scalars(select(AuditEvent.action).order_by(AuditEvent.created_at)))


# ============================================================ email addresses (D-070)


@pytest.mark.parametrize(
    "raw",
    ["Priya@Example.com", " meena.sharma+shop@gmail.com ", "o'brien@shop.co.in", "a@b.in",
     "ravi@दुकान.भारत", "x_y-z@sub.domain.example.org"],
)  # fmt: skip
def test_good_addresses_are_accepted_and_normalized(raw: str) -> None:
    out = validate_email(raw)
    assert out == raw.strip().lower()


@pytest.mark.parametrize(
    ("raw", "why"),
    [("", "Enter"), ("plainaddress", "exactly one @"), ("a@@b.com", "exactly one @"), ("@shop.in", "before"),
     ("meena@", "after"), ("me na@shop.in", "spaces"), (".meena@shop.in", "dot"), ("me..na@shop.in", "dot"),
     ("meena@shop", "look like"), ("meena@shop.c", "end like"), ("meena@-shop.in", "look like"),
     ("meena@192.168.1.1", "IP"), ("meena@[1.2.3.4]", "IP"), ("x" * 65 + "@shop.in", "64"),
     ("meena@" + "a" * 64 + ".in", "valid domain"), ('"meena"@shop.in', "before")],
)  # fmt: skip
def test_bad_addresses_say_what_is_wrong(raw: str, why: str) -> None:
    with pytest.raises(EmailProblem, match=why):
        validate_email(raw)


def test_typo_suggestions() -> None:
    assert suggest("meena@gmial.com") == "meena@gmail.com"
    assert suggest("ravi@yaho.co.in") == "ravi@yahoo.co.in"
    assert suggest("ravi@hotmial.com") == "ravi@hotmail.com"
    assert suggest("ravi@gmail.com") is None and suggest("owner@sharmakitchen.in") is None


def test_the_api_refuses_a_bad_email_in_plain_words(client: TestClient, auth_headers: dict) -> None:
    r = client.post("/api/team", json={"email": "priya@shop", "name": "Priya"}, headers=auth_headers)
    assert r.status_code == 422 and "should look like gmail.com" in r.text


# ============================================================ passwords (D-071)


def test_password_rules_follow_nist_2025() -> None:
    assert "at least 15" in password_problems("short-password")[0]
    assert password_problems(NEW_PASSWORD) == []
    assert "at most 128" in password_problems("x1" * 70)[0]
    assert password_problems("1122334455667788")  # common
    assert password_problems("abcdefghijklmnopq") and password_problems("9876543210987654")  # runs
    assert password_problems("sharma kitchen store!", business="Sharma Kitchen Store")
    assert password_problems("priyanair2026!!", name="Priya Nair")
    assert password_problems("priya.nair@shop.in", email="priya.nair@shop.in")
    assert password_problems("priya loves mango lassi", name="Priya Nair") == []  # a name inside is fine


def test_long_unicode_passwords_are_kept_whole_and_normalized() -> None:
    long_hindi = "मिक्सर ग्राइंडर कितने का है भाई " * 3  # ~100 characters, ~280 bytes
    h = hash_password(long_hindi)
    assert verify_password(long_hindi, h) and not verify_password(long_hindi[:-5], h)
    composed, decomposed = "café au lait for everyone", "café au lait for everyone"
    assert verify_password(decomposed, hash_password(composed))  # NFC: the same password
    assert not verify_password(NEW_PASSWORD, "")  # an invited account without a password


def test_old_hashes_still_work_and_are_upgraded_at_sign_in(client: TestClient, user) -> None:  # noqa: ANN001
    old = bcrypt.hashpw(b"short-old-pass", bcrypt.gensalt()).decode()  # pre-Week 13: 8+ characters
    with session_scope() as s:
        s.execute(update(User).where(User.user_id == user.user_id).values(password_hash=old))
    assert needs_rehash(old)
    login(client, user.email, "short-old-pass")  # nobody is forced to change (NIST: no rotation)
    with session_scope() as s:
        h = s.get(User, user.user_id).password_hash
    assert h.startswith("v2:") and verify_password("short-old-pass", h)


def test_password_check_endpoint(client: TestClient) -> None:
    r = client.post(
        "/api/auth/password-check", json={"password": "Sharma Kitchen", "business": "Sharma Kitchen"}
    )
    body = r.json()
    assert r.status_code == 200 and not body["ok"] and body["min_length"] == 15 and len(body["problems"]) == 2
    assert client.post("/api/auth/password-check", json={"password": NEW_PASSWORD}).json()["ok"] is True


# ============================================================ invitations (D-072)


def test_invitation_from_email_to_first_sign_in(client: TestClient, user, auth_headers: dict) -> None:  # noqa: ANN001
    r = client.post("/api/team", json={"email": "Priya@Shop.in", "name": "Priya Nair"}, headers=auth_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["invited"] and body["temporary_password"] is None and body["member"]["invited"]
    member = next(
        m for m in client.get("/api/team", headers=auth_headers).json() if m["email"] == "priya@shop.in"
    )
    assert member["invited"] and member["invite_expires_at"] and not member["email_verified"]

    [mail] = mailbox(client, "priya@shop.in")
    assert "invited you" in mail["subject"] and "Choose your password" in mail["text"]
    secret = invite_secret(mail)
    with session_scope() as s:  # only a keyed hash is stored
        assert secret not in str(s.scalars(select(UserToken.secret_hash)).all())

    # no password yet: nothing signs in
    assert client.post("/api/auth/login", data={"username": "priya@shop.in", "password": ""}).status_code in (
        401,
        422,
    )
    info = client.post("/api/auth/invite/check", json={"token": secret}).json()
    assert info["email"] == "priya@shop.in" and info["name"] == "Priya Nair"
    weak = client.post("/api/auth/invite/accept", json={"token": secret, "password": "priyanair2026!!"})
    assert weak.status_code == 422 and "your name" in weak.text  # the link still works after this
    ok = client.post("/api/auth/invite/accept", json={"token": secret, "password": NEW_PASSWORD})
    assert ok.status_code == 200 and ok.json()["email"] == "priya@shop.in"
    headers = login(client, "priya@shop.in", NEW_PASSWORD)
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["email_verified"] and not me["must_change_password"]
    again = client.post("/api/auth/invite/accept", json={"token": secret, "password": NEW_PASSWORD + "!"})
    assert again.status_code == 410 and "already used" in again.text
    assert "auth.invite_accepted" in audit_actions() and "team.invite_sent" in audit_actions()


def test_resend_ends_the_old_link_and_cancel_ends_the_new(client: TestClient, auth_headers: dict) -> None:
    pid = client.post("/api/team", json={"email": "kiran@shop.in"}, headers=auth_headers).json()["member"][
        "user_id"
    ]
    first = invite_secret(mailbox(client, "kiran@shop.in")[0])
    assert client.post(f"/api/team/{pid}/invite", headers=auth_headers).status_code == 200
    second = invite_secret(mailbox(client, "kiran@shop.in")[0])
    assert first != second
    assert client.post("/api/auth/invite/check", json={"token": first}).status_code == 410
    assert client.post("/api/auth/invite/check", json={"token": second}).status_code == 200
    assert client.delete(f"/api/team/{pid}/invite", headers=auth_headers).status_code == 200
    assert client.post("/api/auth/invite/check", json={"token": second}).status_code == 410


def test_an_expired_invitation_is_refused(client: TestClient, auth_headers: dict) -> None:
    client.post("/api/team", json={"email": "late@shop.in"}, headers=auth_headers)
    secret = invite_secret(mailbox(client, "late@shop.in")[0])
    with session_scope() as s:
        s.execute(update(UserToken).values(expires_at=utcnow() - timedelta(minutes=1)))
    r = client.post("/api/auth/invite/accept", json={"token": secret, "password": NEW_PASSWORD})
    assert r.status_code == 410 and "Ask your admin" in r.text


def test_without_email_the_admin_makes_a_temporary_password(
    env, client: TestClient, auth_headers: dict
) -> None:  # noqa: ANN001
    env(APP_ENV="production")  # production, no SMTP: no mailbox either
    r = client.post("/api/team", json={"email": "asha@shop.in"}, headers=auth_headers)
    assert r.status_code == 422 and "temporary password" in r.text
    assert client.get("/api/team/email", headers=auth_headers).json() == {
        "can_email": False, "live": False, "test_mailbox": False}  # fmt: skip
    r = client.post("/api/team", json={"email": "asha@shop.in", "method": "password"}, headers=auth_headers)
    temp = r.json()["temporary_password"]
    assert r.status_code == 201 and len(temp) == 19 and not password_problems(temp)
    assert client.get("/api/mailbox").status_code == 404


# ============================================================ forgot password (D-072)


def test_forgot_password_end_to_end(client: TestClient, user, salesperson) -> None:  # noqa: ANN001
    old = login(client, salesperson.email)
    unknown = client.post("/api/auth/forgot", json={"email": "nobody@shop.in"})
    known = client.post("/api/auth/forgot", json={"email": salesperson.email.upper()})
    assert (
        unknown.status_code == known.status_code == 200 and unknown.json() == known.json()
    )  # no enumeration
    assert mailbox(client, "nobody@shop.in") == []
    [mail] = mailbox(client, salesperson.email)
    code = code_in(mail)
    assert "15 minutes" in mail["text"] and len(code) == 6

    wrong = client.post("/api/auth/reset", json={"email": salesperson.email, "code": "000000",
                                                 "new_password": NEW_PASSWORD})  # fmt: skip
    assert wrong.status_code == 422 and "wrong or has expired" in wrong.text
    spaced = f"{code[:3]} {code[3:]}"  # as printed in the email
    ok = client.post(
        "/api/auth/reset", json={"email": salesperson.email, "code": spaced, "new_password": NEW_PASSWORD}
    )
    assert ok.status_code == 200, ok.text
    assert client.get("/api/leads", headers=old).status_code == 401  # every session ended
    assert (
        client.post(
            "/api/auth/login", data={"username": salesperson.email, "password": TEST_PASSWORD}
        ).status_code
        == 401
    )
    login(client, salesperson.email, NEW_PASSWORD)
    reused = client.post("/api/auth/reset", json={"email": salesperson.email, "code": code,
                                                  "new_password": NEW_PASSWORD + "!"})  # fmt: skip
    assert reused.status_code == 422  # single use
    notice = mailbox(client, salesperson.email)[0]
    assert notice["subject"] == "Your Lead desk password was changed" and code not in notice["text"]
    with session_scope() as s:
        u = s.get(User, salesperson.user_id)
        assert u.email_verified_at is not None and u.password_changed_at is not None
    assert {"auth.reset_requested", "auth.password_reset_by_code"} <= set(audit_actions())


def test_five_wrong_codes_end_the_code(client: TestClient, salesperson) -> None:  # noqa: ANN001
    client.post("/api/auth/forgot", json={"email": salesperson.email})
    code = code_in(mailbox(client, salesperson.email)[0])
    bad = "111111" if code != "111111" else "222222"
    for _ in range(5):
        client.post(
            "/api/auth/reset", json={"email": salesperson.email, "code": bad, "new_password": NEW_PASSWORD}
        )
    r = client.post(
        "/api/auth/reset", json={"email": salesperson.email, "code": code, "new_password": NEW_PASSWORD}
    )
    assert r.status_code == 422  # the right code no longer works either
    assert "auth.reset_code_blocked" in audit_actions()
    line = describe(AuditAction.RESET_CODE_BLOCKED, "Ravi", {"attempts": 5}, salesperson.email)
    assert line == f"{salesperson.email}'s reset code stopped working after 5 wrong tries"


def test_an_expired_code_is_refused(client: TestClient, salesperson) -> None:  # noqa: ANN001
    client.post("/api/auth/forgot", json={"email": salesperson.email})
    code = code_in(mailbox(client, salesperson.email)[0])
    with session_scope() as s:
        s.execute(update(UserToken).values(expires_at=utcnow() - timedelta(seconds=1)))
    r = client.post(
        "/api/auth/reset", json={"email": salesperson.email, "code": code, "new_password": NEW_PASSWORD}
    )
    assert r.status_code == 422


def test_reset_works_while_locked_out_and_ends_the_lock(client: TestClient, salesperson) -> None:  # noqa: ANN001
    for _ in range(5):
        client.post("/api/auth/login", data={"username": salesperson.email, "password": "wrong-password"})
    locked = client.post("/api/auth/login", data={"username": salesperson.email, "password": TEST_PASSWORD})
    assert locked.status_code == 429
    client.post("/api/auth/forgot", json={"email": salesperson.email})
    code = code_in(mailbox(client, salesperson.email)[0])
    client.post(
        "/api/auth/reset", json={"email": salesperson.email, "code": code, "new_password": NEW_PASSWORD}
    )
    login(client, salesperson.email, NEW_PASSWORD)  # OWASP: a reset is never blocked by the lockout


def test_forgot_password_limits(client: TestClient, salesperson) -> None:  # noqa: ANN001
    for _ in range(7):
        assert client.post("/api/auth/forgot", json={"email": salesperson.email}).status_code == 200
    assert len(mailbox(client, salesperson.email)) == 5  # over 5 an hour: same answer, no email
    for _ in range(3):
        client.post("/api/auth/forgot", json={"email": "someone@else.in"})
    r = client.post("/api/auth/forgot", json={"email": "third@else.in"})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0  # 10 an hour from one address
    assert client.post("/api/auth/forgot", json={"email": "not-an-email"}).status_code == 422


def test_deactivated_people_get_no_code(client: TestClient, auth_headers: dict, salesperson) -> None:  # noqa: ANN001
    client.patch(f"/api/team/{salesperson.user_id}", json={"is_active": False}, headers=auth_headers)
    assert client.post("/api/auth/forgot", json={"email": salesperson.email}).status_code == 200
    assert mailbox(client, salesperson.email) == []


# ============================================================ admins help by email


def test_admin_sends_a_reset_code_instead_of_a_password(
    client: TestClient, auth_headers: dict, salesperson
) -> None:  # noqa: ANN001
    r = client.post(
        f"/api/team/{salesperson.user_id}/reset-password", json={"method": "email"}, headers=auth_headers
    )
    assert r.status_code == 200 and r.json()["emailed"] and r.json()["temporary_password"] is None
    code = code_in(mailbox(client, salesperson.email)[0])
    ok = client.post(
        "/api/auth/reset", json={"email": salesperson.email, "code": code, "new_password": NEW_PASSWORD}
    )
    assert ok.status_code == 200
    assert "team.reset_email_sent" in audit_actions()


def test_a_temporary_password_tells_the_person_by_email(
    client: TestClient, auth_headers: dict, salesperson
) -> None:  # noqa: ANN001
    r = client.post(f"/api/team/{salesperson.user_id}/reset-password", headers=auth_headers)
    assert r.json()["temporary_password"]
    [notice] = mailbox(client, salesperson.email)
    assert "temporary password" in notice["text"] and r.json()["temporary_password"] not in notice["text"]


def test_admin_corrects_an_email(client: TestClient, auth_headers: dict, salesperson) -> None:  # noqa: ANN001
    old_headers = login(client, salesperson.email)
    r = client.patch(
        f"/api/team/{salesperson.user_id}", json={"email": "Ravi.New@Shop.in"}, headers=auth_headers
    )
    assert r.status_code == 200 and r.json()["email"] == "ravi.new@shop.in"
    assert client.get("/api/leads", headers=old_headers).status_code == 401
    assert mailbox(client, salesperson.email) and mailbox(client, "ravi.new@shop.in")  # both told
    taken = client.patch(
        f"/api/team/{salesperson.user_id}", json={"email": "owner@example.com"}, headers=auth_headers
    )
    assert taken.status_code in (409, 422)


# ============================================================ your own account


def test_change_your_own_email_needs_both_codes(client: TestClient, salesperson) -> None:  # noqa: ANN001
    headers = login(client, salesperson.email)
    wrong = client.post("/api/auth/email", json={"new_email": "ravi@new.in", "current_password": "nope"},
                        headers=headers)  # fmt: skip
    assert wrong.status_code == 422 and "current password" in wrong.text
    r = client.post("/api/auth/email", json={"new_email": "Ravi@New.in", "current_password": TEST_PASSWORD},
                    headers=headers)  # fmt: skip
    assert r.status_code == 200 and r.json()["pending_email"] == "ravi@new.in"
    assert client.get("/api/auth/me", headers=headers).json()["pending_email"] == "ravi@new.in"
    code_new = code_in(mailbox(client, "ravi@new.in")[0])
    code_old = code_in(mailbox(client, salesperson.email)[0])
    swapped = client.post("/api/auth/email/confirm", json={"code_new": code_old, "code_old": code_new},
                          headers=headers)  # fmt: skip
    assert swapped.status_code == 422
    done = client.post(
        "/api/auth/email/confirm", json={"code_new": code_new, "code_old": code_old}, headers=headers
    )
    assert done.status_code == 200, done.text
    assert client.get("/api/leads", headers=headers).status_code == 401  # other sessions end
    fresh = {"Authorization": f"Bearer {done.json()['access_token']}"}
    me = client.get("/api/auth/me", headers=fresh).json()
    assert me["email"] == "ravi@new.in" and me["email_verified"] and me["pending_email"] is None
    told = mailbox(client, salesperson.email)[0]
    assert told["subject"] == "Your Lead desk email was changed" and "ravi@new.in" in told["text"]
    login(client, "ravi@new.in")


def test_confirm_an_email_that_was_never_verified(client: TestClient, user) -> None:  # noqa: ANN001
    headers = login(client, user.email)
    assert client.get("/api/auth/me", headers=headers).json()["email_verified"] is False
    assert client.post("/api/auth/email/verify", headers=headers).status_code == 200
    code = code_in(mailbox(client, user.email)[0])
    r = client.post("/api/auth/email/verify/confirm", json={"code": code}, headers=headers)
    assert r.status_code == 200 and r.json()["email_verified"] is True
    assert client.post("/api/auth/email/verify", headers=headers).status_code == 422  # already done


def test_change_your_own_name_and_password_notice(client: TestClient, salesperson) -> None:  # noqa: ANN001
    headers = login(client, salesperson.email)
    r = client.patch("/api/auth/me", json={"name": "  Ravi   Kumar "}, headers=headers)
    assert r.status_code == 200 and r.json()["name"] == "Ravi Kumar"
    r = client.post("/api/auth/password", json={"current_password": TEST_PASSWORD, "new_password": NEW_PASSWORD},
                    headers=headers)  # fmt: skip
    assert r.status_code == 200
    assert mailbox(client, salesperson.email)[0]["subject"] == "Your Lead desk password was changed"
    assert "auth.profile_changed" in audit_actions()


# ============================================================ sending (SMTP)


class FakeSMTP:
    sent: list[EmailMessage] = []
    fail: int = 0

    def __init__(self, host: str, port: int) -> None:
        self.host, self.port = host, port

    def __enter__(self) -> FakeSMTP:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def starttls(self) -> None:
        pass

    def login(self, user: str, password: str) -> None:
        pass

    def send_message(self, msg: EmailMessage) -> None:
        if FakeSMTP.fail:
            FakeSMTP.fail -= 1
            raise smtplib.SMTPServerDisconnected("connection lost")
        FakeSMTP.sent.append(msg)


@pytest.fixture
def smtp(env, monkeypatch: pytest.MonkeyPatch) -> type[FakeSMTP]:  # noqa: ANN001
    env(SMTP_HOST="smtp.shop.in", EMAIL_FROM="Sharma Kitchen <desk@shop.in>")
    FakeSMTP.sent, FakeSMTP.fail = [], 0
    monkeypatch.setattr(outbox, "SMTP_FACTORY", FakeSMTP)
    return FakeSMTP


def test_sent_by_smtp_with_text_and_html_then_codes_are_removed(client: TestClient, user, smtp) -> None:  # noqa: ANN001
    client.post("/api/auth/forgot", json={"email": user.email})
    assert deliver_queued() == {"sent": 1}
    [msg] = smtp.sent
    assert (
        msg["To"] == user.email
        and "desk@shop.in" in msg["From"]
        and msg["Auto-Submitted"] == "auto-generated"
    )
    kinds = {part.get_content_type() for part in msg.walk()}
    assert {"text/plain", "text/html"} <= kinds
    with session_scope() as s:
        row = s.scalars(select(OutboundEmail)).one()
        assert row.status == "sent" and row.body_text == outbox.REDACTED and row.body_html == ""
    assert client.get("/api/mailbox").status_code == 404  # email is live: no mailbox


def test_failed_sends_are_retried_then_given_up(client: TestClient, user, smtp) -> None:  # noqa: ANN001
    smtp.fail = 99
    client.post("/api/auth/forgot", json={"email": user.email})
    assert deliver_queued() == {"retry": 1}
    with session_scope() as s:
        for _ in range(4):
            s.execute(update(OutboundEmail).values(next_attempt_at=utcnow()))
            s.commit()
            deliver_queued()
        row = s.scalars(select(OutboundEmail)).one()
        s.refresh(row)
        assert row.status == "failed" and row.attempts == 5 and "connection lost" in row.last_error


def test_unsafe_email_settings_refuse_production(env) -> None:  # noqa: ANN001
    from app.ops import config_check

    env(APP_ENV="production", JWT_SECRET="x" * 40, SMTP_HOST="smtp.shop.in")
    assert "EMAIL_FROM" in [f.key for f in config_check.errors(get_settings())]
    env(EMAIL_FROM="desk@shop.in", TEST_MAILBOX="true")
    assert "TEST_MAILBOX" in [f.key for f in config_check.errors(get_settings())]


# ============================================================ rate limits and errors (D-073)


def test_every_api_route_is_rate_limited(env) -> None:  # noqa: ANN001
    from app.main import create_app

    env(API_RATE_LIMIT_PER_MINUTE="5")
    with TestClient(create_app()) as c:
        codes = [c.get("/api/leads").status_code for _ in range(7)]
        assert codes[:5] == [401] * 5 and codes[5:] == [429, 429]
        limited = c.get("/api/leads")
        assert (
            limited.json()["detail"].startswith("Too many requests")
            and int(limited.headers["Retry-After"]) >= 1
        )
        assert c.get("/api/health").status_code in (200, 503)  # monitors are never limited
        other = c.get("/api/leads", headers={"Authorization": "Bearer someone-else"})
        assert other.status_code == 401  # each session has its own allowance


def test_unexpected_errors_answer_json_with_a_trace_id(
    client: TestClient,
    user,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    def boom(*_: object) -> None:
        raise RuntimeError("database exploded")

    monkeypatch.setattr("app.api.privacy.notice", boom)
    r = client.get("/api/privacy", headers={"X-Request-ID": "trace-123"})
    assert r.status_code == 500 and r.json()["trace_id"] == "trace-123"
    assert "trace-123" in r.json()["detail"] and "exploded" not in r.text  # no internals to the browser
    assert any("unexpected error" in rec.message for rec in caplog.records)


def test_no_sql_injection_or_html_in_emails(client: TestClient, auth_headers: dict) -> None:
    r = client.get("/api/leads", params={"q": "' OR 1=1 --"}, headers=auth_headers)
    assert r.status_code == 200 and r.json() == []
    client.post(
        "/api/team", json={"email": "x@shop.in", "name": "<script>alert(1)</script>"}, headers=auth_headers
    )
    deliver_queued()
    with session_scope() as s:
        html = s.scalars(select(OutboundEmail.body_html)).one()
    assert "<script>" not in html and "&lt;script&gt;" in html


# ============================================================ privacy (D-074)


def test_privacy_notice_is_public_and_follows_the_settings(
    client: TestClient, user, auth_headers: dict
) -> None:  # noqa: ANN001
    r = client.get("/api/privacy")
    assert r.status_code == 200
    notice = r.json()
    text = str(notice)
    assert (
        notice["ready"] is False and "Data Protection Board" in text and "90 days" in text and "STOP" in text
    )
    bad = client.put("/api/settings/privacy", json={"contact_email": "privacy@shop"}, headers=auth_headers)
    assert bad.status_code == 422
    client.put("/api/settings/privacy", headers=auth_headers,
               json={"contact_name": "Meena Sharma", "contact_email": "Privacy@Shop.in", "extra": "We are closed on Sundays."})  # fmt: skip
    retention = client.get("/api/settings/retention", headers=auth_headers).json()
    client.put(
        "/api/settings/retention", headers=auth_headers, json={**retention, "erase_inactive_after_months": 24}
    )
    notice = client.get("/api/privacy").json()
    text = str(notice)
    assert (
        notice["ready"] and "privacy@shop.in" in text and "24 months" in text and "closed on Sundays" in text
    )


def test_admins_download_a_customers_data(
    client: TestClient, user, auth_headers: dict, sales_headers: dict
) -> None:  # noqa: ANN001
    with session_scope() as s:
        lead = Lead(business_id=user.business_id, name="Arjun", contact_phone="+919845012345")
        s.add(lead)
        s.flush()
        s.add(Message(business_id=user.business_id, lead_id=lead.lead_id, channel="whatsapp",
                      direction="inbound", sender="customer", text="Price of the mixer?"))  # fmt: skip
        lead_id = lead.lead_id
    r = client.get(f"/api/leads/{lead_id}/export", headers=auth_headers)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert (
        data["customer"]["contact_phone"] == "+919845012345"
        and data["messages"][0]["text"] == "Price of the mixer?"
    )
    assert client.get(f"/api/leads/{lead_id}/export", headers=sales_headers).status_code == 403
    assert "lead.exported" in audit_actions()


# ============================================================ upgrade from Week 12


def test_people_from_before_week13_keep_signing_in(client: TestClient) -> None:
    owner = register_business("old-owner@shop.in")
    seller = add_member(owner.business_id, "old-seller@shop.in")
    with session_scope() as s:
        for u in (owner, seller):
            row = s.get(User, u.user_id)
            row.email_verified_at = row.password_changed_at = None
        assert s.scalar(select(func.count()).select_from(UserToken)) == 0
    login(client, "old-owner@shop.in")
    login(client, "old-seller@shop.in")


def test_a_used_invitation_link_stays_dead_on_its_own(client: TestClient, auth_headers: dict) -> None:
    """The link is single-use by itself, not only because the account now has a password."""
    pid = client.post("/api/team", json={"email": "once@shop.in"}, headers=auth_headers).json()["member"][
        "user_id"
    ]
    secret = invite_secret(mailbox(client, "once@shop.in")[0])
    assert (
        client.post("/api/auth/invite/accept", json={"token": secret, "password": NEW_PASSWORD}).status_code
        == 200
    )
    with session_scope() as s:
        s.get(User, pid).password_hash = ""  # as if the person had no password again
    again = client.post("/api/auth/invite/accept", json={"token": secret, "password": NEW_PASSWORD + "!"})
    assert again.status_code == 410
