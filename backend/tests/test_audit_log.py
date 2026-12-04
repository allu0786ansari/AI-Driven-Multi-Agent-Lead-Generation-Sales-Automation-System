"""Week 10: the audit log page (filters, plain words, CSV) and the tamper-evident chain (D-054)."""

from __future__ import annotations

import csv
import io
import threading
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.db.models import AuditEvent, Lead
from app.db.session import get_engine, session_scope
from app.services.audit_chain import AuditChain, seal_all
from tests.conftest import add_member, login


def _rows(client: TestClient, headers: dict, query: str = "") -> list[dict]:
    r = client.get(f"/api/audit{query}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def busy_day(client: TestClient, user, auth_headers: dict) -> dict:  # noqa: ANN001
    """A few things an admin does in a day."""
    ravi = add_member(user.business_id, "ravi@example.com")
    with session_scope() as s:
        s.add(Lead(business_id=user.business_id, name="Kiran", lead_id="L1"))
    client.post(
        "/api/leads/L1/assign", json={"user_id": ravi.user_id, "note": "call today"}, headers=auth_headers
    )
    rates = client.get("/api/settings/rates", headers=auth_headers).json()
    client.put("/api/settings/rates", json={**rates, "marketing": "0.95"}, headers=auth_headers)
    client.patch(f"/api/team/{ravi.user_id}", json={"max_open_leads": 20}, headers=auth_headers)
    for _ in range(5):
        client.post("/api/auth/login", data={"username": "ravi@example.com", "password": "nope"})
    return {"ravi": ravi}


def test_entries_in_plain_words(client: TestClient, auth_headers: dict, busy_day: dict) -> None:
    by_action = {r["action"]: r for r in _rows(client, auth_headers)}
    assert (
        by_action["lead.assigned"]["summary"]
        == "owner@example.com gave Kiran's lead to Ravi - note: call today"
    )
    assert by_action["settings.changed"]["summary"] == (
        "owner@example.com changed WhatsApp message prices: marketing 0.8631 → 0.95"
    )
    assert (
        by_action["team.user_updated"]["summary"]
        == "owner@example.com changed Ravi: open-lead limit none → 20"
    )
    assert by_action["auth.login_locked"]["summary"] == "Ravi was locked out after 5 wrong passwords"
    assert by_action["auth.login_failed"]["summary"] == "Failed sign-in for Ravi (wrong password)"
    assert (
        by_action["lead.assigned"]["category"] == "leads"
        and by_action["lead.assigned"]["label"] == "Lead given out"
    )


def test_filters_who_what_about_and_when(
    client: TestClient, auth_headers: dict, user, busy_day: dict
) -> None:  # noqa: ANN001
    ravi = busy_day["ravi"]
    assert {r["action"] for r in _rows(client, auth_headers, "?category=sign_in")} == {
        "auth.login", "auth.login_failed", "auth.login_locked"
    }  # fmt: skip
    assert {r["action"] for r in _rows(client, auth_headers, f"?actor_user_id={user.user_id}&category=team")} == {
        "team.user_updated"
    }  # fmt: skip
    about_ravi = _rows(client, auth_headers, f"?target_id={ravi.user_id}")
    assert {r["action"] for r in about_ravi} >= {"team.user_updated", "auth.login_locked"}
    assert _rows(client, auth_headers, "?target_id=L1")[0]["target_name"] == "Kiran's lead"
    today = datetime.now(UTC).date()
    assert _rows(client, auth_headers, f"?from_date={today + timedelta(days=2)}") == []
    assert (
        len(
            _rows(
                client,
                auth_headers,
                f"?from_date={today - timedelta(days=1)}&to_date={today + timedelta(days=1)}",
            )
        )
        > 5
    )
    assert client.get("/api/audit?category=nope", headers=auth_headers).status_code == 422
    # Paging back: no entry twice, none skipped.
    everything = _rows(client, auth_headers, "?limit=200")
    first = _rows(client, auth_headers, "?limit=3")
    rest = _rows(client, auth_headers, f"?limit=200&before={first[-1]['created_at']}")
    assert [r["audit_id"] for r in first + rest] == [r["audit_id"] for r in everything]
    meta = client.get("/api/audit/meta", headers=auth_headers).json()
    assert {"key": "sign_in", "label": "Sign-ins"} in meta["categories"]
    assert {p["name"] for p in meta["people"]} == {"owner@example.com", "Ravi"}


def test_csv_export(client: TestClient, auth_headers: dict, busy_day: dict) -> None:
    seal_all()
    r = client.get("/api/audit/export?category=leads", headers=auth_headers)
    assert r.headers["content-disposition"].startswith('attachment; filename="audit-log-')
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0] == ["time (UTC)", "number", "who", "what", "description", "about", "ip", "entry hash"]
    assert rows[1][3:6] == [
        "Lead given out",
        "owner@example.com gave Kiran's lead to Ravi - note: call today",
        "Kiran's lead",
    ]
    assert rows[1][1].isdigit() and len(rows[1][7]) == 64


# =============================================================== the chain


def _sql(statement: str) -> None:
    with get_engine().begin() as c:
        c.execute(text(statement))


def test_sealed_chain_is_intact_and_the_database_refuses_changes(
    client: TestClient,
    user,
    auth_headers: dict,
    busy_day: dict,  # noqa: ANN001
) -> None:
    report = client.get("/api/audit/verify", headers=auth_headers).json()
    assert report["intact"] and report["unsealed"] == 0 and report["checked"] == report["head_seq"] > 5
    assert len(report["head_hash"]) == 64
    with session_scope() as s:
        seqs = s.scalars(select(AuditEvent.seq).order_by(AuditEvent.seq)).all()
    assert seqs == list(range(1, len(seqs) + 1))
    with pytest.raises(IntegrityError, match="append-only"):
        _sql("DELETE FROM audit_log WHERE seq = 2")
    with pytest.raises(IntegrityError, match="cannot be changed"):
        _sql("UPDATE audit_log SET actor = 'someone else' WHERE seq = 2")


def test_tampering_behind_the_dashboard_is_found(
    client: TestClient, auth_headers: dict, busy_day: dict
) -> None:
    client.get("/api/audit/verify", headers=auth_headers)
    # Someone with the database file removes the protection and edits an old entry...
    _sql("DROP TRIGGER audit_log_sealed_is_final")
    _sql("DROP TRIGGER audit_log_no_delete")
    _sql('UPDATE audit_log SET detail = \'{"to": "Asha"}\' WHERE seq = 3')
    report = client.get("/api/audit/verify", headers=auth_headers).json()
    assert not report["intact"] and report["problem"] == "Entry #3 was changed after it was recorded."
    assert report["checked"] == 2 and report["problem_audit_id"]
    # ... or edits the link to the previous entry.
    with session_scope() as s:
        link = s.scalar(select(AuditEvent.prev_hash).where(AuditEvent.seq == 2))
    _sql(f"UPDATE audit_log SET prev_hash = '{'f' * 64}' WHERE seq = 2")
    report = client.get("/api/audit/verify", headers=auth_headers).json()
    assert report["problem"] == "The chain is broken before entry #2."
    _sql(f"UPDATE audit_log SET prev_hash = '{link}' WHERE seq = 2")  # (put back)
    # ... or deletes one.
    _sql("DELETE FROM audit_log WHERE seq = 3")
    report = client.get("/api/audit/verify", headers=auth_headers).json()
    assert report["problem"] == "Entry #3 is missing (deleted outside the dashboard)."


def test_new_entries_are_sealed_in_order_and_two_sealers_never_fork(user) -> None:  # noqa: ANN001
    from app.domain.audit import AuditAction
    from app.domain.principal import Principal
    from app.services.audit import AuditService

    with session_scope() as s:
        for i in range(20):
            AuditService(s, Principal.system(user.business_id)).record(AuditAction.NURTURE_RUN, sent=i)
    errors: list[Exception] = []

    def sealer() -> None:
        try:
            seal_all()
        except IntegrityError as exc:  # the other one got there first: no harm done
            errors.append(exc)

    threads = [threading.Thread(target=sealer) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    seal_all()
    with session_scope() as s:
        report = AuditChain(s, user.business_id).verify()
        sent = [
            e.detail["sent"]
            for e in s.scalars(
                select(AuditEvent).where(AuditEvent.action == "nurture.run").order_by(AuditEvent.seq)
            )
        ]
    assert report.intact and report.unsealed == 0 and report.checked >= 20
    assert sent == list(range(20))  # numbered in the order they happened


def test_salespeople_cannot_read_or_check_the_log(client: TestClient, sales_headers: dict, user) -> None:  # noqa: ANN001
    for path in ("/api/audit", "/api/audit/meta", "/api/audit/verify", "/api/audit/export"):
        assert client.get(path, headers=sales_headers).status_code == 403
    other = add_member(user.business_id, "second.admin@example.com", role="admin")
    assert client.get("/api/audit/verify", headers=login(client, other.email)).json()["intact"]
