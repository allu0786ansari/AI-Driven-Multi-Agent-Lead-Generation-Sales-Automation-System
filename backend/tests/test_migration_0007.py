"""Week 7: a Week 6 database upgrades to businesses + team accounts without losing anything (D-041)."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.auth.security import hash_password
from app.config import BACKEND_DIR
from app.db.session import init_engine, session_scope
from app.services.auth import AuthService

BUSINESS = "11111111-2222-3333-4444-555555555555"
NOW = "2026-10-20 10:00:00"


def _cfg(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["database_url"] = url
    return cfg


def _week6_database(tmp_path: Path) -> str:
    url = f"sqlite:///{(tmp_path / 'week6.db').as_posix()}"
    command.upgrade(_cfg(url), "0006")
    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO users (user_id, email, password_hash, business_name, product_category, "
                "is_active, created_at) VALUES (:id, 'owner@shop.in', :pw, 'Sharma Kitchen', 'Kitchen', 1, :now)"
            ),
            {"id": BUSINESS, "pw": hash_password("old-password-number-1"), "now": NOW},
        )
        c.execute(
            text(
                "INSERT INTO leads (lead_id, user_id, status, qualify_slots, is_human_takeover, whatsapp_opt_in, "
                "opted_out, nurture_step, messaging_cost_estimate, created_at, last_activity_at, name) "
                "VALUES ('L1', :b, 'hot', '{}', 0, 0, 0, 0, 0, :now, :now, 'Asha')"
            ),
            {"b": BUSINESS, "now": NOW},
        )
        c.execute(
            text(
                "INSERT INTO products (product_id, user_id, sku, name, category, price, currency, description, "
                "key_attributes, stock_status, last_updated) "
                "VALUES ('P1', :b, 'AF-6L', 'CrispAir 6L', 'Air fryers', 6799, 'INR', '', '{}', 'in_stock', :now)"
            ),
            {"b": BUSINESS, "now": NOW},
        )
        c.execute(
            text(
                "INSERT INTO lead_activity (activity_id, user_id, lead_id, actor, kind, detail, created_at) "
                "VALUES ('A1', :b, 'L1', 'owner@shop.in', 'takeover', '{}', :now), "
                "('A2', :b, 'L1', 'system', 'status', '{}', :now)"
            ),
            {"b": BUSINESS, "now": NOW},
        )
        c.execute(
            text(
                "INSERT INTO business_settings (user_id, key, value, updated_at) VALUES (:b, 'nurture', '{}', :now)"
            ),
            {"b": BUSINESS, "now": NOW},
        )
    engine.dispose()
    return url


def test_week6_data_becomes_a_business_with_its_first_admin(tmp_path: Path) -> None:
    url = _week6_database(tmp_path)
    command.upgrade(_cfg(url), "head")
    engine = create_engine(url)
    with engine.connect() as c:
        assert c.execute(text("SELECT business_id, business_name FROM businesses")).all() == [
            (BUSINESS, "Sharma Kitchen")
        ]
        assert c.execute(
            text("SELECT user_id, business_id, email, role, must_change_password FROM users")
        ).all() == [(BUSINESS, BUSINESS, "owner@shop.in", "admin", 0)]
        assert c.execute(text("SELECT business_id, name FROM leads")).all() == [(BUSINESS, "Asha")]
        assert c.execute(text("SELECT business_id, sku FROM products")).all() == [(BUSINESS, "AF-6L")]
        assert c.execute(text("SELECT business_id FROM business_settings")).scalar() == BUSINESS
        assert dict(c.execute(text("SELECT activity_id, actor_user_id FROM lead_activity")).all()) == {
            "A1": BUSINESS,  # the old login's work belongs to the new admin
            "A2": None,
        }
    for table in ("leads", "products", "messages", "notifications", "lead_activity", "meta_events"):
        cols = {col["name"] for col in inspect(engine).get_columns(table)}
        assert "business_id" in cols and "user_id" not in cols, table
    engine.dispose()

    init_engine(url)  # the same email and password still sign in
    with session_scope() as s:
        signed = AuthService(s).sign_in("owner@shop.in", "old-password-number-1")
        assert signed.user.role == "admin" and signed.user.business.business_name == "Sharma Kitchen"


def test_downgrade_returns_to_one_login_per_business(tmp_path: Path) -> None:
    url = _week6_database(tmp_path)
    command.upgrade(_cfg(url), "head")
    engine = create_engine(url)
    with engine.begin() as c:  # a salesperson added in Week 7 does not survive a downgrade
        c.execute(
            text(
                "INSERT INTO users (user_id, business_id, email, name, password_hash, role, is_active, "
                "must_change_password, token_version, created_at) "
                "VALUES ('U2', :b, 'ravi@shop.in', 'Ravi', 'x', 'salesperson', 1, 0, 0, :now)"
            ),
            {"b": BUSINESS, "now": NOW},
        )
    engine.dispose()
    command.downgrade(_cfg(url), "0006")
    engine = create_engine(url)
    with engine.connect() as c:
        assert c.execute(text("SELECT user_id, email, business_name FROM users")).all() == [
            (BUSINESS, "owner@shop.in", "Sharma Kitchen")
        ]
        assert c.execute(text("SELECT user_id FROM leads")).scalar() == BUSINESS
    assert "businesses" not in inspect(engine).get_table_names()
    engine.dispose()
    command.upgrade(_cfg(url), "head")  # and up again
