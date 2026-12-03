"""Week 9: a Week 8 database upgrades; alerts queued at the upgrade are still delivered (D-050)."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from sqlalchemy import create_engine, inspect, select, text

from app.alerts.notify import deliver_notifications
from app.db.models import Notification, NotificationDelivery
from app.db.session import init_engine, session_scope
from tests.test_migration_0007 import _cfg

B = "11111111-2222-3333-4444-555555555555"
NOW = "2026-12-03 10:00:00"


def _week8_database(tmp_path: Path) -> str:
    url = f"sqlite:///{(tmp_path / 'week8.db').as_posix()}"
    command.upgrade(_cfg(url), "0008")
    with create_engine(url).begin() as c:
        c.execute(
            text("INSERT INTO businesses VALUES (:b, 'Sharma Kitchen', 'Kitchen', 1, :now)"),
            {"b": B, "now": NOW},
        )
        for uid, email, name, role in (
            ("U-ADMIN", "owner@shop.in", "Meena", "admin"),
            ("U-RAVI", "ravi@shop.in", "Ravi", "salesperson"),
        ):
            c.execute(
                text(
                    "INSERT INTO users (user_id, business_id, email, name, password_hash, role, is_active, "
                    "must_change_password, token_version, created_at) VALUES (:u, :b, :e, :n, 'x', :r, 1, 0, 0, :now)"
                ),
                {"u": uid, "b": B, "e": email, "n": name, "r": role, "now": NOW},
            )
        c.execute(
            text(
                "INSERT INTO leads (lead_id, business_id, status, qualify_slots, is_human_takeover, whatsapp_opt_in, "
                "opted_out, nurture_step, messaging_cost_estimate, created_at, last_activity_at, assigned_user_id) "
                "VALUES ('L1', :b, 'hot', '{}', 0, 0, 0, 0, 0, :now, :now, 'U-RAVI')"
            ),
            {"b": B, "now": NOW},
        )
        for nid, status, channels in (("N-QUEUED", "queued", "[]"), ("N-SENT", "sent", '["email"]')):
            c.execute(
                text(
                    "INSERT INTO notifications (notification_id, business_id, lead_id, kind, title, body, "
                    "idempotency_key, status, channels_sent, attempts, next_attempt_at, created_at) "
                    "VALUES (:n, :b, 'L1', 'hot_lead', 'Hot', 'Body', :n, :s, :ch, 0, :now, :now)"
                ),
                {"n": nid, "b": B, "s": status, "ch": channels, "now": NOW},
            )
    return url  # fmt: skip


def test_upgrade_keeps_alerts_and_delivers_the_queued_one(tmp_path: Path) -> None:
    url = _week8_database(tmp_path)
    command.upgrade(_cfg(url), "head")
    tables = set(inspect(create_engine(url)).get_table_names())
    assert {"alert_preferences", "notification_deliveries", "sign_in_attempts"} <= tables

    init_engine(url)
    assert deliver_notifications() == {"logged": 1}  # log mode: written to the log, nothing sent
    with session_scope() as s:
        sent = s.get(Notification, "N-SENT")
        assert (sent.status, sent.channels_sent) == ("sent", ["email"])  # the old record stays
        rows = s.execute(select(NotificationDelivery.notification_id, NotificationDelivery.address)).all()
        assert rows == [("N-QUEUED", "ravi@shop.in")]  # planned now, to the lead's owner

    command.downgrade(_cfg(url), "0008")
    assert "notification_deliveries" not in set(inspect(create_engine(url)).get_table_names())
    command.upgrade(_cfg(url), "head")
