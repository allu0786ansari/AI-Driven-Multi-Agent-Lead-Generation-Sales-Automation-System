"""The tamper-evident audit log (Week 10, D-054).

Every audit entry is "sealed" by the worker within seconds of being written: it gets
the next number in its business's sequence and a SHA-256 hash of its own content plus
the previous entry's hash. Changing an old entry changes its hash; deleting one leaves
a gap in the numbers or a break in the chain. `verify()` walks the chain and names the
first entry that doesn't match.

What it protects against: someone editing or deleting entries directly in the
database file (the dashboard can't - nothing in the code updates or deletes them,
and SQLite triggers refuse it too). What it can't: someone who rewrites the whole
chain from that point on, or removes the newest entries. Against that, compare the
latest number and hash with one noted earlier (shown on the Audit page, written to
the server log at every seal, and kept in every daily backup).

Sealing is done by one worker, in order, so the chain never forks; entries are
written by many requests at once and only numbered here.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AuditEvent
from app.db.session import session_scope

log = logging.getLogger(__name__)

GENESIS = "0" * 64


def _utc(dt: datetime) -> str:
    aware = dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    return aware.astimezone(UTC).isoformat(timespec="microseconds")


def canonical(e: AuditEvent, seq: int) -> bytes:
    """The entry's content, in one fixed byte form (key order, separators, UTC time)."""
    return json.dumps(
        {
            "audit_id": e.audit_id,
            "business_id": e.business_id,
            "seq": seq,
            "created_at": _utc(e.created_at),
            "actor_user_id": e.actor_user_id,
            "actor": e.actor,
            "action": e.action,
            "target_type": e.target_type,
            "target_id": e.target_id,
            "detail": e.detail or {},
            "ip": e.ip,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")


def entry_hash(prev_hash: str, e: AuditEvent, seq: int) -> str:
    return hashlib.sha256(prev_hash.encode("ascii") + b"\n" + canonical(e, seq)).hexdigest()


@dataclass(frozen=True)
class ChainReport:
    intact: bool
    checked: int  # sealed entries checked
    unsealed: int  # written in the last few seconds, not numbered yet
    head_seq: int | None
    head_hash: str | None
    problem: str | None = None
    problem_seq: int | None = None
    problem_audit_id: str | None = None


class AuditChain:
    def __init__(self, session: Session, business_id: str) -> None:
        self._session = session
        self._business_id = business_id

    def _head(self) -> tuple[int, str]:
        row = self._session.execute(
            select(AuditEvent.seq, AuditEvent.entry_hash)
            .where(AuditEvent.business_id == self._business_id, AuditEvent.seq.is_not(None))
            .order_by(AuditEvent.seq.desc())
            .limit(1)
        ).first()
        return (row[0], row[1]) if row else (0, GENESIS)

    def seal(self, limit: int = 1000) -> int:
        """Number and hash the unsealed entries, oldest first. Returns how many."""
        pending = self._session.scalars(
            select(AuditEvent)
            .where(AuditEvent.business_id == self._business_id, AuditEvent.seq.is_(None))
            .order_by(AuditEvent.created_at, AuditEvent.audit_id)
            .limit(limit)
        ).all()
        seq, prev = self._head()
        for e in pending:
            seq += 1
            e.seq, e.prev_hash, e.entry_hash = seq, prev, entry_hash(prev, e, seq)
            prev = e.entry_hash
        self._session.flush()
        if pending:
            log.info(
                "audit log sealed", extra={"business_id": self._business_id, "head_seq": seq, "head": prev}
            )
        return len(pending)

    def verify(self) -> ChainReport:
        rows = self._session.scalars(
            select(AuditEvent)
            .where(AuditEvent.business_id == self._business_id, AuditEvent.seq.is_not(None))
            .order_by(AuditEvent.seq)
        ).all()
        unsealed = self._session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.business_id == self._business_id, AuditEvent.seq.is_(None))
        )
        prev, expected = GENESIS, 1
        for e in rows:
            report = None
            if e.seq != expected:
                report = (f"Entry #{expected} is missing (deleted outside the dashboard).", expected)
            elif e.prev_hash != prev:
                report = (f"The chain is broken before entry #{e.seq}.", e.seq)
            elif entry_hash(prev, e, e.seq) != e.entry_hash:
                report = (f"Entry #{e.seq} was changed after it was recorded.", e.seq)
            if report is not None:
                return ChainReport(
                    False, expected - 1, unsealed or 0, rows[-1].seq, rows[-1].entry_hash,
                    report[0], report[1], e.audit_id,
                )  # fmt: skip
            prev, expected = e.entry_hash, expected + 1
        head = rows[-1] if rows else None
        return ChainReport(
            True, len(rows), unsealed or 0, head.seq if head else None, head.entry_hash if head else None
        )


def seal_all() -> int:
    """For the worker: seal every business's new entries. Returns the total sealed."""
    total = 0
    with session_scope() as s:
        businesses = s.scalars(
            select(AuditEvent.business_id).where(AuditEvent.seq.is_(None)).distinct()
        ).all()
        for business_id in businesses:
            total += AuditChain(s, business_id).seal()
    return total
