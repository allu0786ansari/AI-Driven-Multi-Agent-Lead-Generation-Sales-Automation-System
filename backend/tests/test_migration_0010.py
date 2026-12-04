"""Week 10: audit entries from before the upgrade are sealed into the chain, oldest first (D-054)."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.session import init_engine, session_scope
from app.services.audit_chain import AuditChain, seal_all
from tests.test_migration_0007 import _cfg

B = "11111111-2222-3333-4444-555555555555"


def test_old_entries_are_sealed_after_the_upgrade(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'week9.db').as_posix()}"
    command.upgrade(_cfg(url), "0009")
    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO businesses VALUES (:b, 'Sharma Kitchen', 'Kitchen', 1, '2026-12-01 09:00:00')"),
            {"b": B},
        )
        for i, day in enumerate(("2026-12-03 10:00:00", "2026-12-01 10:00:00", "2026-12-02 10:00:00")):
            c.execute(
                text(
                    "INSERT INTO audit_log (audit_id, business_id, actor, action, detail, created_at) "
                    "VALUES (:a, :b, 'owner@shop.in', 'auth.login', :d, :t)"
                ),
                {"a": f"A{i}", "b": B, "d": "{}", "t": day},
            )
    command.upgrade(_cfg(url), "head")
    init_engine(url)
    assert seal_all() == 3
    with session_scope() as s:
        report = AuditChain(s, B).verify()
        order = s.execute(text("SELECT audit_id FROM audit_log ORDER BY seq")).scalars().all()
    assert report.intact and report.checked == 3
    assert order == ["A1", "A2", "A0"]  # by when they happened
    with pytest.raises(IntegrityError):
        with create_engine(url).begin() as c:
            c.execute(text("DELETE FROM audit_log"))
    command.downgrade(_cfg(url), "0009")
    assert "seq" not in {col["name"] for col in inspect(create_engine(url)).get_columns("audit_log")}
    with create_engine(url).begin() as c:  # the triggers went with the downgrade
        assert c.execute(text("SELECT count(*) FROM sqlite_master WHERE type = 'trigger'")).scalar() == 0
    command.upgrade(_cfg(url), "head")
