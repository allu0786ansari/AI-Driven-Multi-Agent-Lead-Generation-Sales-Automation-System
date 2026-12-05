"""user_sessions, error_groups, error_events, perf_buckets; users.phone, job_title, theme,
deleted_at (Week 14, sessions, error tracking, performance monitoring, profiles)

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-08 10:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.db.base

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("phone", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("job_title", sa.String(length=80), nullable=True))
        batch.add_column(sa.Column("theme", sa.String(length=8), nullable=False, server_default="system"))
        batch.add_column(sa.Column("deleted_at", app.db.base.UTCDateTime(), nullable=True))

    op.create_table(
        "user_sessions",
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("business_id", sa.String(length=36), nullable=False),
        sa.Column("token_version", sa.Integer(), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("last_seen_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("expires_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("ip", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=300), nullable=True),
        sa.Column("ended_at", app.db.base.UTCDateTime(), nullable=True),
        sa.Column("ended_reason", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], name=op.f("fk_user_sessions_user_id_users")),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.business_id"], name=op.f("fk_user_sessions_business_id_businesses")
        ),
        sa.PrimaryKeyConstraint("session_id", name=op.f("pk_user_sessions")),
    )
    op.create_index(op.f("ix_user_sessions_expires_at"), "user_sessions", ["expires_at"])
    op.create_index(op.f("ix_user_sessions_user_id_ended_at"), "user_sessions", ["user_id", "ended_at"])

    op.create_table(
        "error_groups",
        sa.Column("group_id", sa.String(length=36), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=120), nullable=False),
        sa.Column("message", sa.String(length=500), nullable=False),
        sa.Column("location", sa.String(length=300), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("users", sa.JSON(), nullable=False),
        sa.Column("first_seen_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("last_seen_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("first_release", sa.String(length=40), nullable=False),
        sa.Column("last_release", sa.String(length=40), nullable=False),
        sa.Column("resolved_at", app.db.base.UTCDateTime(), nullable=True),
        sa.Column("resolved_by", sa.String(length=255), nullable=True),
        sa.Column("regressed_at", app.db.base.UTCDateTime(), nullable=True),
        sa.PrimaryKeyConstraint("group_id", name=op.f("pk_error_groups")),
        sa.UniqueConstraint("fingerprint", name=op.f("uq_error_groups_fingerprint")),
    )
    op.create_index(op.f("ix_error_groups_status_last_seen_at"), "error_groups", ["status", "last_seen_at"])

    op.create_table(
        "error_events",
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("group_id", sa.String(length=36), nullable=False),
        sa.Column("at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("trace_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("release", sa.String(length=40), nullable=False),
        sa.Column("where", sa.String(length=300), nullable=False),
        sa.Column("device", sa.String(length=120), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["error_groups.group_id"],
            name=op.f("fk_error_events_group_id_error_groups"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_error_events")),
    )
    op.create_index(op.f("ix_error_events_group_id"), "error_events", ["group_id"])
    op.create_index(op.f("ix_error_events_at"), "error_events", ["at"])

    op.create_table(
        "perf_buckets",
        sa.Column("start", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("span", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("errors", sa.Integer(), nullable=False),
        sa.Column("total", sa.Float(), nullable=False),
        sa.Column("maximum", sa.Float(), nullable=False),
        sa.Column("buckets", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("start", "span", "kind", "name", name=op.f("pk_perf_buckets")),
    )


def downgrade() -> None:
    op.drop_table("perf_buckets")
    op.drop_index(op.f("ix_error_events_at"), table_name="error_events")
    op.drop_index(op.f("ix_error_events_group_id"), table_name="error_events")
    op.drop_table("error_events")
    op.drop_index(op.f("ix_error_groups_status_last_seen_at"), table_name="error_groups")
    op.drop_table("error_groups")
    op.drop_index(op.f("ix_user_sessions_user_id_ended_at"), table_name="user_sessions")
    op.drop_index(op.f("ix_user_sessions_expires_at"), table_name="user_sessions")
    op.drop_table("user_sessions")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("deleted_at")
        batch.drop_column("theme")
        batch.drop_column("job_title")
        batch.drop_column("phone")
