"""Week 8: a Week 7 database upgrades to lead ownership without losing anything (D-045)."""

from __future__ import annotations

import json
from pathlib import Path

from alembic import command
from sqlalchemy import create_engine, text

from tests.test_migration_0007 import _cfg

B = "11111111-2222-3333-4444-555555555555"
NOW = "2026-11-20 10:00:00"


def _week7_database(tmp_path: Path) -> str:
    url = f"sqlite:///{(tmp_path / 'week7.db').as_posix()}"
    command.upgrade(_cfg(url), "0007")
    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO businesses VALUES (:b, 'Sharma Kitchen', 'Kitchen', 1, :now)"),
            {"b": B, "now": NOW},
        )
        for uid, email, name, role, active in (
            ("U-ADMIN", "owner@shop.in", "Meena", "admin", 1),
            ("U-RAVI", "ravi@shop.in", "Ravi", "salesperson", 1),
            ("U-OLD", "old@shop.in", "Old", "salesperson", 0),
        ):
            c.execute(
                text(
                    "INSERT INTO users (user_id, business_id, email, name, password_hash, role, is_active, "
                    "must_change_password, token_version, created_at) "
                    "VALUES (:u, :b, :e, :n, 'x', :r, :a, 0, 0, :now)"
                ),
                {"u": uid, "b": B, "e": email, "n": name, "r": role, "a": active, "now": NOW},
            )
        for lid, assigned, status in (
            ("L-NAME", "Ravi", "hot"),  # by name
            ("L-EMAIL", " RAVI@shop.in ", "contacted"),  # by email, any case and spaces
            ("L-ADMIN", "owner@shop.in", "warm"),  # an admin's takeover: admins don't own leads
            ("L-OLD", "old@shop.in", "new"),  # deactivated: back to the queue
            ("L-TEXT", "someone at the shop", "cold"),
            ("L-WON", "Ravi", "converted"),
        ):
            c.execute(
                text(
                    "INSERT INTO leads (lead_id, business_id, status, qualify_slots, is_human_takeover, "
                    "whatsapp_opt_in, opted_out, nurture_step, messaging_cost_estimate, created_at, "
                    "last_activity_at, assigned_to) VALUES (:l, :b, :s, '{}', 0, 0, 0, 0, 0, :now, :now, :a)"
                ),
                {"l": lid, "b": B, "s": status, "a": assigned, "now": NOW},
            )
        c.execute(
            text(
                "INSERT INTO lead_activity (activity_id, business_id, lead_id, actor, kind, detail, created_at) "
                "VALUES ('A1', :b, 'L-WON', 'ravi@shop.in', 'status', '{\"old\": \"hot\", \"new\": \"converted\"}', "
                "'2026-11-21 09:00:00')"
            ),
            {"b": B},
        )
    engine.dispose()
    return url


def test_week7_assignments_become_owners(tmp_path: Path) -> None:
    url = _week7_database(tmp_path)
    command.upgrade(_cfg(url), "head")
    engine = create_engine(url)
    with engine.connect() as c:
        owners = dict(c.execute(text("SELECT lead_id, assigned_user_id FROM leads")).all())
        assert owners == {
            "L-NAME": "U-RAVI", "L-EMAIL": "U-RAVI", "L-ADMIN": None, "L-OLD": None, "L-TEXT": None, "L-WON": "U-RAVI",
        }  # fmt: skip
        history = c.execute(
            text("SELECT lead_id, to_user_id, reason FROM lead_assignments ORDER BY lead_id")
        ).all()
        assert history == [
            ("L-EMAIL", "U-RAVI", "migrated"),
            ("L-NAME", "U-RAVI", "migrated"),
            ("L-WON", "U-RAVI", "migrated"),
        ]
        closed = dict(
            c.execute(text("SELECT lead_id, closed_at FROM leads WHERE closed_at IS NOT NULL")).all()
        )
        assert list(closed) == ["L-WON"] and str(closed["L-WON"]).startswith("2026-11-21 09:00")
        codes = dict(c.execute(text("SELECT user_id, referral_code FROM users")).all())
        assert codes["U-ADMIN"] is None and len(codes["U-RAVI"]) == 6 and len(codes["U-OLD"]) == 6
        assert c.execute(text("SELECT count(*) FROM credit_entries")).scalar() == 0  # no points for the past
        # Whatever the old field said stays on the lead's record, matched or not.
        notes = {
            lid: json.loads(d)
            for lid, d in c.execute(
                text("SELECT lead_id, detail FROM lead_activity WHERE kind = 'assign'")
            ).all()
        }
        assert notes["L-TEXT"] == {
            "reason": "migrated",
            "was": "someone at the shop",
            "old": None,
            "new": None,
        }
        assert notes["L-NAME"]["new"] == "Ravi" and notes["L-ADMIN"]["was"] == "owner@shop.in"
        assert len(notes) == 6
        assert c.execute(text("PRAGMA foreign_key_check")).all() == []
    engine.dispose()

    command.downgrade(_cfg(url), "0007")
    engine = create_engine(url)
    with engine.connect() as c:
        back = dict(c.execute(text("SELECT lead_id, assigned_to FROM leads")).all())
        assert back["L-NAME"] == "ravi@shop.in" and back["L-TEXT"] == "someone at the shop"
        assert back["L-OLD"] == "old@shop.in"
        assert c.execute(text("SELECT count(*) FROM lead_activity WHERE kind = 'assign'")).scalar() == 0
    engine.dispose()
    command.upgrade(_cfg(url), "head")
