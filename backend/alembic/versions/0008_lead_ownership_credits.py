"""lead ownership, assignment history, referral codes, credit ledger

- leads: assigned_user_id / assigned_at (who owns it), sourced_by_user_id (whose
  referral link brought it; never changes), closed_at. The free-text assigned_to
  goes: a value that names an active salesperson (email or name) becomes that
  owner; anything else (e.g. an admin's email from a takeover) leaves the lead
  in the admin's "Unassigned" queue.
- users: referral_code (every salesperson gets one), max_open_leads.
- messages.sent_by_user_id; lead_assignments; credit_entries; notification_reads
  (each person's own read state; alerts already read stay read) (D-045, D-046).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-03 09:00:00
"""

from __future__ import annotations

import secrets
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.db.base

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # same as app.domain.referral


def _code() -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))


def upgrade() -> None:
    conn = op.get_bind()
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("referral_code", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("max_open_leads", sa.Integer(), nullable=True))
        batch.create_unique_constraint(batch.f("uq_users_referral_code"), ["referral_code"])
    taken: set[str] = set()
    for (user_id,) in conn.execute(sa.text("SELECT user_id FROM users WHERE role = 'salesperson'")).all():
        code = _code()
        while code in taken:
            code = _code()
        taken.add(code)
        conn.execute(sa.text("UPDATE users SET referral_code = :c WHERE user_id = :u"), {"c": code, "u": user_id})

    with op.batch_alter_table("leads") as batch:
        batch.add_column(sa.Column("assigned_user_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("assigned_at", app.db.base.UTCDateTime(), nullable=True))
        batch.add_column(sa.Column("sourced_by_user_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("closed_at", app.db.base.UTCDateTime(), nullable=True))
        batch.create_foreign_key(batch.f("fk_leads_assigned_user_id_users"), "users", ["assigned_user_id"], ["user_id"])
        batch.create_foreign_key(
            batch.f("fk_leads_sourced_by_user_id_users"), "users", ["sourced_by_user_id"], ["user_id"]
        )
        batch.create_index(
            batch.f("ix_leads_business_id_assigned_user_id_status"), ["business_id", "assigned_user_id", "status"]
        )

    # assigned_to (free text) -> the salesperson it names, if any.
    conn.execute(
        sa.text(
            "UPDATE leads SET assigned_user_id = (SELECT u.user_id FROM users u WHERE u.business_id = "
            "leads.business_id AND u.role = 'salesperson' AND u.is_active = 1 AND (lower(u.email) = "
            "lower(trim(leads.assigned_to)) OR (u.name != '' AND lower(u.name) = lower(trim(leads.assigned_to)))) "
            "LIMIT 1), assigned_at = last_activity_at WHERE assigned_to IS NOT NULL AND trim(assigned_to) != ''"
        )
    )
    conn.execute(sa.text("UPDATE leads SET assigned_at = NULL WHERE assigned_user_id IS NULL"))
    # closed_at: when the lead was last marked Bought / Lost, else its last activity.
    conn.execute(
        sa.text(
            "UPDATE leads SET closed_at = COALESCE((SELECT max(a.created_at) FROM lead_activity a WHERE "
            "a.lead_id = leads.lead_id AND a.kind = 'status' AND json_extract(a.detail, '$.new') = leads.status), "
            "last_activity_at) WHERE status IN ('converted', 'lost')"
        )
    )
    # Keep what the old field said on the lead's own record, whether or not it named a salesperson,
    # so nothing typed there is lost (the downgrade puts it back from here).
    conn.execute(
        sa.text(
            "INSERT INTO lead_activity (activity_id, business_id, lead_id, actor, actor_user_id, kind, detail, "
            "created_at) SELECT lower(hex(randomblob(16))), business_id, lead_id, 'system', NULL, 'assign', "
            "json_object('reason', 'migrated', 'was', trim(assigned_to), 'old', NULL, 'new', (SELECT CASE "
            "WHEN u.name != '' THEN u.name ELSE u.email END FROM users u WHERE u.user_id = leads.assigned_user_id)), "
            "CURRENT_TIMESTAMP FROM leads WHERE assigned_to IS NOT NULL AND trim(assigned_to) != ''"
        )
    )
    with op.batch_alter_table("leads") as batch:
        batch.drop_column("assigned_to")

    with op.batch_alter_table("messages") as batch:
        batch.add_column(sa.Column("sent_by_user_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(batch.f("fk_messages_sent_by_user_id_users"), "users", ["sent_by_user_id"], ["user_id"])

    op.create_table(
        "lead_assignments",
        sa.Column("assignment_id", sa.String(length=36), nullable=False),
        sa.Column("business_id", sa.String(length=36), nullable=False),
        sa.Column("lead_id", sa.String(length=36), nullable=False),
        sa.Column("from_user_id", sa.String(length=36), nullable=True),
        sa.Column("to_user_id", sa.String(length=36), nullable=True),
        sa.Column("assigned_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"], ["users.user_id"], name=op.f("fk_lead_assignments_assigned_by_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.business_id"], name=op.f("fk_lead_assignments_business_id_businesses")
        ),
        sa.ForeignKeyConstraint(["from_user_id"], ["users.user_id"], name=op.f("fk_lead_assignments_from_user_id_users")),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.lead_id"], name=op.f("fk_lead_assignments_lead_id_leads")),
        sa.ForeignKeyConstraint(["to_user_id"], ["users.user_id"], name=op.f("fk_lead_assignments_to_user_id_users")),
        sa.PrimaryKeyConstraint("assignment_id", name=op.f("pk_lead_assignments")),
    )
    with op.batch_alter_table("lead_assignments") as batch:
        batch.create_index(batch.f("ix_lead_assignments_business_id_created_at"), ["business_id", "created_at"])
        batch.create_index(batch.f("ix_lead_assignments_lead_id_created_at"), ["lead_id", "created_at"])
    # The mapped owners get a history row, so every owner has a recorded assignment.
    conn.execute(
        sa.text(
            "INSERT INTO lead_assignments (assignment_id, business_id, lead_id, from_user_id, to_user_id, "
            "assigned_by_user_id, reason, note, created_at) SELECT lower(hex(randomblob(16))), business_id, "
            "lead_id, NULL, assigned_user_id, NULL, 'migrated', '', "
            "assigned_at FROM leads WHERE assigned_user_id IS NOT NULL"
        )
    )

    op.create_table(
        "credit_entries",
        sa.Column("entry_id", sa.String(length=36), nullable=False),
        sa.Column("business_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("lead_id", sa.String(length=36), nullable=True),
        sa.Column("rule", sa.String(length=40), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("reverses_entry_id", sa.String(length=36), nullable=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.business_id"], name=op.f("fk_credit_entries_business_id_businesses")
        ),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.lead_id"], name=op.f("fk_credit_entries_lead_id_leads")),
        sa.ForeignKeyConstraint(
            ["reverses_entry_id"],
            ["credit_entries.entry_id"],
            name=op.f("fk_credit_entries_reverses_entry_id_credit_entries"),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], name=op.f("fk_credit_entries_user_id_users")),
        sa.PrimaryKeyConstraint("entry_id", name=op.f("pk_credit_entries")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_credit_entries_idempotency_key")),
    )
    with op.batch_alter_table("credit_entries") as batch:
        batch.create_index(
            batch.f("ix_credit_entries_business_id_user_id_created_at"), ["business_id", "user_id", "created_at"]
        )
        batch.create_index(batch.f("ix_credit_entries_lead_id"), ["lead_id"])

    op.create_table(
        "notification_reads",
        sa.Column("notification_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("read_at", app.db.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["notification_id"],
            ["notifications.notification_id"],
            name=op.f("fk_notification_reads_notification_id_notifications"),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], name=op.f("fk_notification_reads_user_id_users")),
        sa.PrimaryKeyConstraint("notification_id", "user_id", name=op.f("pk_notification_reads")),
    )


def downgrade() -> None:
    op.drop_table("notification_reads")
    op.drop_table("credit_entries")
    op.drop_table("lead_assignments")
    with op.batch_alter_table("messages") as batch:
        batch.drop_constraint("fk_messages_sent_by_user_id_users", type_="foreignkey")
        batch.drop_column("sent_by_user_id")
    with op.batch_alter_table("leads") as batch:
        batch.add_column(sa.Column("assigned_to", sa.String(length=255), nullable=True))
    op.execute(
        "UPDATE leads SET assigned_to = COALESCE((SELECT u.email FROM users u WHERE u.user_id = "
        "leads.assigned_user_id), (SELECT json_extract(a.detail, '$.was') FROM lead_activity a WHERE "
        "a.lead_id = leads.lead_id AND a.kind = 'assign' AND json_extract(a.detail, '$.reason') = 'migrated' "
        "ORDER BY a.created_at DESC LIMIT 1))"
    )
    op.execute(
        "DELETE FROM lead_activity WHERE kind = 'assign' AND json_extract(detail, '$.reason') = 'migrated'"
    )
    with op.batch_alter_table("leads") as batch:
        batch.drop_index("ix_leads_business_id_assigned_user_id_status")
        batch.drop_constraint("fk_leads_sourced_by_user_id_users", type_="foreignkey")
        batch.drop_constraint("fk_leads_assigned_user_id_users", type_="foreignkey")
        batch.drop_column("closed_at")
        batch.drop_column("sourced_by_user_id")
        batch.drop_column("assigned_at")
        batch.drop_column("assigned_user_id")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("uq_users_referral_code", type_="unique")
        batch.drop_column("max_open_leads")
        batch.drop_column("referral_code")
