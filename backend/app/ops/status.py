"""Small facts about the installation, kept in the `system_status` table (D-058)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.db.models import SystemStatus


def read(session: Session, key: str) -> dict[str, Any]:
    row = session.get(SystemStatus, key)
    return dict(row.value) if row is not None else {}


def write(session: Session, key: str, **value: Any) -> dict[str, Any]:
    """Replace the value under `key` (adds "at": now unless given)."""
    value.setdefault("at", utcnow().isoformat())
    row = session.get(SystemStatus, key)
    if row is None:
        session.add(SystemStatus(key=key, value=value))
    else:
        row.value = value
    session.flush()
    return value


def when(value: dict[str, Any], field: str = "at") -> datetime | None:
    raw = value.get(field)
    return datetime.fromisoformat(raw) if raw else None
