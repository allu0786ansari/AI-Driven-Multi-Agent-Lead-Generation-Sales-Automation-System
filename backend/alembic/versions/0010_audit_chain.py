"""tamper-evident audit log: sequence, hash chain, append-only triggers

- audit_log gains seq (1, 2, 3 ... per business), prev_hash and entry_hash. The
  worker fills them ("seals" the entry) within seconds; existing entries are sealed
  the same way after the upgrade, oldest first (D-054).
- On SQLite, triggers refuse to delete any audit entry and to change one once it
  is sealed. Someone with direct access to the database file can still remove the
  triggers; the hash chain then shows which entry was changed or deleted.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-04 18:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TRIGGERS = {
    "audit_log_no_delete": (
        "CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log "
        "BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END"
    ),
    "audit_log_sealed_is_final": (
        "CREATE TRIGGER audit_log_sealed_is_final BEFORE UPDATE ON audit_log WHEN OLD.seq IS NOT NULL "
        "BEGIN SELECT RAISE(ABORT, 'a sealed audit entry cannot be changed'); END"
    ),
}


def upgrade() -> None:
    with op.batch_alter_table("audit_log") as batch:
        batch.add_column(sa.Column("seq", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("prev_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("entry_hash", sa.String(length=64), nullable=True))
        batch.create_unique_constraint("uq_audit_log_business_id_seq", ["business_id", "seq"])
    if op.get_bind().dialect.name == "sqlite":
        for sql in TRIGGERS.values():
            op.execute(sql)


def downgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        for name in TRIGGERS:
            op.execute(f"DROP TRIGGER IF EXISTS {name}")
    with op.batch_alter_table("audit_log") as batch:
        batch.drop_constraint("uq_audit_log_business_id_seq", type_="unique")
        batch.drop_column("entry_hash")
        batch.drop_column("prev_hash")
        batch.drop_column("seq")
