"""Week 7: team accounts, roles, permissions, audit (D-041, D-042)."""

from __future__ import annotations

import dataclasses
import re
from datetime import timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import get_settings
from app.db.base import utcnow
from app.db.enums import Role
from app.db.models import AuditEvent, Lead, LeadActivity, Product, User
from app.db.session import session_scope
from app.domain.errors import PermissionDenied, RuleViolation
from app.domain.principal import Principal
from app.domain.roles import Permission, permissions_of
from app.repositories import UserRepository
from app.repositories.base import BusinessScopedRepository
from app.services.team import TeamService, temporary_password
from tests.conftest import TEST_PASSWORD, add_member, login, register_business

TEMP = re.compile(r"^[a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4}$")


def _audit(*actions: str) -> list[str]:
    with session_scope() as s:
        q = select(AuditEvent.action).order_by(AuditEvent.created_at)
        if actions:
            q = q.where(AuditEvent.action.in_(actions))
        return list(s.scalars(q))


# ------------------------------------------------------------------ the rules themselves


def test_admin_can_do_everything_a_salesperson_cannot_run_the_business() -> None:
    assert permissions_of(Role.ADMIN) == frozenset(Permission)
    sales = permissions_of(Role.SALESPERSON)
    assert {Permission.LEADS_VIEW, Permission.LEADS_WORK, Permission.CATALOG_VIEW} <= sales
    for p in (
        Permission.TEAM_MANAGE, Permission.AUDIT_VIEW, Permission.LEADS_ERASE, Permission.SETTINGS_MANAGE,
        Permission.CATALOG_MANAGE, Permission.COSTS_VIEW, Permission.SYSTEM_VIEW, Permission.NURTURE_RUN,
    ):  # fmt: skip
        assert p not in sales, p
    assert permissions_of("owner") == frozenset()  # unknown role: nothing


def test_principal_cannot_be_changed_after_it_is_made() -> None:
    me = Principal.for_user(user_id="u1", business_id="b1", email="ravi@x.in", role="salesperson")
    with pytest.raises(dataclasses.FrozenInstanceError):
        me.role = Role.ADMIN  # type: ignore[misc]
    with pytest.raises(PermissionDenied):
        me.require(Permission.TEAM_MANAGE)
    assert Principal.system("b1").can(Permission.TEAM_MANAGE) and Principal.system("b1").label == "system"


def test_temporary_passwords_are_readable_and_random() -> None:
    made = {temporary_password() for _ in range(200)}
    assert len(made) == 200 and all(TEMP.match(p) for p in made)


def test_scoped_repository_never_sees_another_business(user) -> None:  # noqa: ANN001
    other = register_business("other@example.com")

    class Products(BusinessScopedRepository[Product]):
        model = Product

    with session_scope() as s:
        mine, theirs = Products(s, user.business_id), Products(s, other.business_id)
        p = theirs.add(
            Product(sku="X1", name="Theirs", category="c", price=1, description="", key_attributes={})
        )
        assert mine.get(p.product_id) is None and mine.find() == [] and mine.count() == 0
        assert theirs.get(p.product_id) is p and theirs.count() == 1
        with pytest.raises(ValueError, match="another business"):
            mine.add(Product(business_id=other.business_id, sku="X2", name="n", category="c", price=1,
                             description="", key_attributes={}))  # fmt: skip
        assert UserRepository(s, user.business_id).get(other.user_id) is None


def test_every_dashboard_route_checks_a_permission(
    client: TestClient, sales_headers, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    """With a role that may do nothing, every /api operation must answer 403.

    A new route added without allow(Permission...) fails here, so nothing is open by accident.
    """
    from app.domain import roles

    monkeypatch.setitem(roles.ROLE_PERMISSIONS, Role.SALESPERSON, frozenset())
    open_on_purpose = {
        "/api/health", "/api/auth/login", "/api/auth/me", "/api/auth/password",
        "/api/auth/logout", "/api/auth/logout-everywhere",  # Week 11: your own session only
        # Week 13: signed out by nature, or your own account only
        "/api/auth/forgot", "/api/auth/reset", "/api/auth/invite/check", "/api/auth/invite/accept",
        "/api/auth/password-check", "/api/mailbox", "/api/auth/email", "/api/auth/email/confirm",
        "/api/auth/email/verify", "/api/auth/email/verify/confirm", "/api/privacy",
        # Week 14: your own devices and data; browser reports
        "/api/auth/sessions", "/api/auth/sessions/{session_id}", "/api/auth/sessions/end-others",
        "/api/auth/me/export", "/api/auth/me/delete", "/api/client-errors", "/api/client-metrics",
    }  # fmt: skip
    checked, open_ = 0, []
    for path, ops in client.get("/openapi.json").json()["paths"].items():
        if not path.startswith("/api") or path in open_on_purpose:
            continue
        url = re.sub(r"\{[^}]+\}", "x", path)
        for method in ops:
            r = client.request(method.upper(), url, headers=sales_headers, json={})
            checked += 1
            if r.status_code != 403:
                open_.append(f"{method.upper()} {path} -> {r.status_code}")
    assert open_ == [] and checked >= 35


# ------------------------------------------------------------------- what each role may use


ADMIN_ONLY = [
    ("get", "/api/team", None),
    ("post", "/api/team", {"email": "x@example.com"}),
    ("get", "/api/audit", None),
    ("get", "/api/analytics/summary", None),  # Week 8: the business's numbers are for admins
    ("get", "/api/analytics/costs", None),
    ("get", "/api/events", None),
    ("get", "/api/meta-events", None),
    ("get", "/api/settings/qualification", None),
    ("get", "/api/nurture/upcoming", None),
    ("post", "/api/nurture/run", None),
    ("put", "/api/settings/nurture", {}),
    ("post", "/api/products", {"sku": "N1", "name": "n", "category": "c", "price": 1}),
    ("delete", "/api/leads/any/personal-data", None),
    ("post", "/api/leads/any/assign", {"user_id": None}),
    ("get", "/api/leads-assignees", None),
    ("get", "/api/performance/team", None),
    ("get", "/api/performance/users/someone", None),
    # Week 9
    ("get", "/api/settings", None),
    ("get", "/api/settings/business", None),
    ("put", "/api/settings/rates", {}),
    ("post", "/api/products/import", None),
    ("post", "/api/team/someone/unlock", None),
]
FOR_EVERYONE = [
    "/api/leads",
    "/api/leads/counts",
    "/api/products",
    "/api/notifications",
    "/api/templates",
    "/api/credits/policy",
    "/api/me/alerts",  # Week 9: your own alert settings
    "/api/products/export",
]


def test_salesperson_is_refused_admin_work(client: TestClient, catalog, sales_headers) -> None:  # noqa: ANN001
    for method, path, body in ADMIN_ONLY:
        kwargs = {"json": body} if body is not None else {}
        r = getattr(client, method)(path, headers=sales_headers, **kwargs)
        assert r.status_code == 403, (method, path, r.status_code)
        assert r.json()["detail"] == "Your role does not allow this. Ask an admin."
    for path in FOR_EVERYONE:
        assert client.get(path, headers=sales_headers).status_code == 200, path


def test_admin_can_use_admin_pages(client: TestClient, catalog, auth_headers) -> None:  # noqa: ANN001
    for path in ("/api/team", "/api/audit", "/api/analytics/costs", "/api/events", "/api/performance/team",
                 "/api/settings/qualification", *FOR_EVERYONE):  # fmt: skip
        assert client.get(path, headers=auth_headers).status_code == 200, path


def test_me_tells_the_dashboard_what_to_show(client: TestClient, auth_headers, sales_headers) -> None:  # noqa: ANN001
    admin = client.get("/api/auth/me", headers=auth_headers).json()
    sales = client.get("/api/auth/me", headers=sales_headers).json()
    assert (admin["role"], admin["role_label"], admin["business_name"]) == ("admin", "Admin", "Test Store")
    assert sales["role"] == "salesperson" and sales["name"] == "Ravi"
    assert "team.manage" in admin["permissions"] and "team.manage" not in sales["permissions"]
    assert sales["business_id"] == admin["business_id"]


# ------------------------------------------------------------------------- the team page


def test_add_a_salesperson_who_must_choose_a_password(client: TestClient, auth_headers) -> None:  # noqa: ANN001
    r = client.post(
        "/api/team", json={"email": " Priya@Example.com ", "name": "Priya", "role": "salesperson",
                           "method": "password"},
        headers=auth_headers,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    body = r.json()
    temp = body["temporary_password"]
    assert TEMP.match(temp) and body["member"]["email"] == "priya@example.com"
    assert body["member"]["must_change_password"] and body["member"]["role_label"] == "Salesperson"

    first = client.post("/api/auth/login", data={"username": "priya@example.com", "password": temp}).json()
    assert first["must_change_password"] is True
    headers = {"Authorization": f"Bearer {first['access_token']}"}
    blocked = client.get("/api/leads", headers=headers)
    assert (blocked.status_code, blocked.json()["detail"]) == (403, "password_change_required")
    assert client.get("/api/auth/me", headers=headers).json()["must_change_password"] is True

    bad = client.post(
        "/api/auth/password", json={"current_password": "nope", "new_password": "x" * 12}, headers=headers
    )
    assert bad.status_code == 422
    short = client.post(
        "/api/auth/password", json={"current_password": temp, "new_password": "short"}, headers=headers
    )
    assert short.status_code == 422 and "at least 15" in short.json()["detail"]
    same = client.post(
        "/api/auth/password", json={"current_password": temp, "new_password": temp}, headers=headers
    )
    assert same.status_code == 422

    changed = client.post(
        "/api/auth/password", json={"current_password": temp, "new_password": "priya-new-password"}, headers=headers
    )  # fmt: skip
    assert changed.status_code == 200 and changed.json()["must_change_password"] is False
    assert client.get("/api/leads", headers=headers).status_code == 401  # the old token is gone
    fresh = {"Authorization": f"Bearer {changed.json()['access_token']}"}
    assert client.get("/api/leads", headers=fresh).status_code == 200
    login(client, "priya@example.com", "priya-new-password")
    assert _audit()[-4:] == ["team.user_created", "auth.login", "auth.password_changed", "auth.login"]


def test_emails_are_unique_and_valid(client: TestClient, auth_headers, salesperson) -> None:  # noqa: ANN001
    dup = client.post("/api/team", json={"email": "RAVI@example.com"}, headers=auth_headers)
    assert dup.status_code == 409 and "already has an account" in dup.json()["detail"]
    assert client.post("/api/team", json={"email": "not-an-email"}, headers=auth_headers).status_code == 422
    assert (
        client.post("/api/team", json={"email": "a@b.c", "role": "owner"}, headers=auth_headers).status_code
        == 422
    )


def test_deactivating_signs_the_person_out_at_once(
    client: TestClient, auth_headers, salesperson, sales_headers
) -> None:  # noqa: ANN001
    assert client.get("/api/leads", headers=sales_headers).status_code == 200
    r = client.patch(f"/api/team/{salesperson.user_id}", json={"is_active": False}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert client.get("/api/leads", headers=sales_headers).status_code == 401
    refused = client.post("/api/auth/login", data={"username": salesperson.email, "password": TEST_PASSWORD})
    assert refused.status_code == 401 and refused.json()["detail"] == "Incorrect email or password"
    with session_scope() as s:
        failed = s.scalar(select(AuditEvent).where(AuditEvent.action == "auth.login_failed"))
        assert failed.detail == {"reason": "deactivated"} and failed.actor == salesperson.email

    client.patch(f"/api/team/{salesperson.user_id}", json={"is_active": True}, headers=auth_headers)
    assert client.get("/api/leads", headers=sales_headers).status_code == 401  # an old token stays dead
    login(client, salesperson.email)
    assert _audit("team.user_deactivated", "team.user_reactivated") == [
        "team.user_deactivated",
        "team.user_reactivated",
    ]


def test_roles_can_change_but_never_your_own(client: TestClient, user, auth_headers, salesperson) -> None:  # noqa: ANN001
    promote = client.patch(
        f"/api/team/{salesperson.user_id}", json={"role": "admin", "name": "Ravi K"}, headers=auth_headers
    )
    assert promote.status_code == 200 and promote.json()["role"] == "admin"
    ravi = login(client, salesperson.email)
    assert client.get("/api/team", headers=ravi).status_code == 200  # new role works on the next request

    for body in ({"role": "salesperson"}, {"is_active": False}):
        r = client.patch(f"/api/team/{user.user_id}", json=body, headers=auth_headers)
        assert r.status_code == 422 and "Ask another admin" in r.json()["detail"]
    # Ravi (now admin) may demote the owner: one admin remains.
    assert (
        client.patch(f"/api/team/{user.user_id}", json={"role": "salesperson"}, headers=ravi).status_code
        == 200
    )
    with session_scope() as s:
        [updated] = [
            e for e in s.scalars(select(AuditEvent).where(AuditEvent.action == "team.user_updated"))
        ][:1]
        assert updated.detail["role"] == ["salesperson", "admin"] and updated.detail["name"] == [
            "Ravi",
            "Ravi K",
        ]


def test_the_last_admin_is_always_kept(user) -> None:  # noqa: ANN001
    with session_scope() as s:  # e.g. from a script, as the system
        team = TeamService(s, Principal.system(user.business_id))
        with pytest.raises(RuleViolation, match="last active admin"):
            team.update(user.user_id, is_active=False)
        with pytest.raises(RuleViolation, match="last active admin"):
            team.update(user.user_id, role="salesperson")


def test_reset_password(client: TestClient, user, auth_headers, salesperson, sales_headers) -> None:  # noqa: ANN001
    r = client.post(f"/api/team/{salesperson.user_id}/reset-password", headers=auth_headers)
    assert r.status_code == 200 and TEMP.match(r.json()["temporary_password"])
    assert client.get("/api/leads", headers=sales_headers).status_code == 401
    old = client.post("/api/auth/login", data={"username": salesperson.email, "password": TEST_PASSWORD})
    assert old.status_code == 401
    new = client.post(
        "/api/auth/login", data={"username": salesperson.email, "password": r.json()["temporary_password"]}
    )  # fmt: skip
    assert new.json()["must_change_password"] is True
    own = client.post(f"/api/team/{user.user_id}/reset-password", headers=auth_headers)
    assert own.status_code == 422 and "Change password" in own.json()["detail"]


def test_team_of_another_business_is_invisible(client: TestClient, auth_headers) -> None:  # noqa: ANN001
    other = register_business("boss@other.example")
    stranger = add_member(other.business_id, "seller@other.example")
    assert (
        client.patch(
            f"/api/team/{stranger.user_id}", json={"is_active": False}, headers=auth_headers
        ).status_code
        == 404
    )
    assert (
        client.post(f"/api/team/{stranger.user_id}/reset-password", headers=auth_headers).status_code == 404
    )
    assert "seller@other.example" not in str(client.get("/api/team", headers=auth_headers).json())


def test_wrong_passwords_are_audited_without_revealing_accounts(client: TestClient, user) -> None:  # noqa: ANN001
    assert (
        client.post("/api/auth/login", data={"username": user.email, "password": "guess-1"}).status_code
        == 401
    )
    assert (
        client.post("/api/auth/login", data={"username": "nobody@x.in", "password": "guess-2"}).status_code
        == 401
    )
    with session_scope() as s:
        [row] = s.scalars(select(AuditEvent).where(AuditEvent.action == "auth.login_failed")).all()
        assert row.detail == {"reason": "wrong password"} and row.ip == "testclient"
        assert "guess" not in str(row.detail)  # never the password


# ------------------------------------------------------------------------ the audit log


def test_audit_log_api(client: TestClient, catalog, auth_headers, salesperson) -> None:  # noqa: ANN001
    client.put(
        "/api/settings/nurture", json=client.get("/api/settings/nurture", headers=auth_headers).json(),
        headers=auth_headers,
    )  # fmt: skip
    pid = client.get("/api/products", headers=auth_headers).json()[0]["product_id"]
    client.patch(f"/api/products/{pid}", json={"price": 999}, headers=auth_headers)
    rows = client.get("/api/audit", headers=auth_headers).json()
    assert [r["action"] for r in rows][:2] == ["catalog.product_changed", "settings.changed"]
    assert rows[0]["detail"]["fields"] == ["price"] and rows[0]["actor"] == "owner@example.com"
    team_only = client.get("/api/audit?action=team", headers=auth_headers).json()
    assert {r["action"] for r in team_only} == {"team.user_created"}
    page = client.get(f"/api/audit?limit=1&before={rows[0]['created_at']}", headers=auth_headers).json()
    assert [r["audit_id"] for r in page] == [rows[1]["audit_id"]]


def test_lead_work_is_recorded_against_the_person(
    client: TestClient, catalog, salesperson, sales_headers
) -> None:  # noqa: ANN001
    with session_scope() as s:
        lead = Lead(
            business_id=salesperson.business_id, contact_phone="+919800000001", name="Asha",
            assigned_user_id=salesperson.user_id,
        )  # fmt: skip
        s.add(lead)
        s.flush()
        lead_id = lead.lead_id
    assert client.post(f"/api/leads/{lead_id}/takeover", headers=sales_headers).status_code == 200
    with session_scope() as s:
        act = s.scalar(select(LeadActivity).where(LeadActivity.lead_id == lead_id))
        assert (act.actor, act.actor_user_id) == ("ravi@example.com", salesperson.user_id)


# --------------------------------------------------------------------------------- tokens


def test_tokens_from_before_week_7_still_work(client: TestClient, user) -> None:  # noqa: ANN001
    s = get_settings()
    now = utcnow()
    old_style = jwt.encode(  # no "ver" claim
        {"sub": user.user_id, "iat": now, "exp": now + timedelta(hours=1)},
        s.jwt_secret,
        algorithm=s.jwt_algorithm,
    )
    assert client.get("/api/leads", headers={"Authorization": f"Bearer {old_style}"}).status_code == 200


def test_a_switched_off_business_cannot_sign_in(client: TestClient, user, auth_headers) -> None:  # noqa: ANN001
    with session_scope() as s:
        s.get(User, user.user_id).business.is_active = False
    assert client.get("/api/leads", headers=auth_headers).status_code == 401
    assert (
        client.post("/api/auth/login", data={"username": user.email, "password": TEST_PASSWORD}).status_code
        == 401
    )


# -------------------------------------------------------------------------------- scripts


def test_create_user_script_adds_team_members(user, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: ANN001
    from scripts.create_user import main

    assert main(["--email", "Meena@Example.com", "--name", "Meena", "--password", TEST_PASSWORD]) == 0
    assert "(salesperson," in capsys.readouterr().out
    assert main(["--email", "backup@example.com", "--role", "admin", "--password", TEST_PASSWORD]) == 0
    assert main(["--email", "meena@example.com", "--password", TEST_PASSWORD]) == 1
    with session_scope() as s:
        roles = {u.email: u.role for u in UserRepository(s, user.business_id).team()}
        audit = s.scalars(select(AuditEvent).where(AuditEvent.actor == "system")).all()
    assert roles == {
        "owner@example.com": "admin",
        "backup@example.com": "admin",
        "meena@example.com": "salesperson",
    }
    assert {a.detail.get("via") for a in audit} >= {"command line"}
