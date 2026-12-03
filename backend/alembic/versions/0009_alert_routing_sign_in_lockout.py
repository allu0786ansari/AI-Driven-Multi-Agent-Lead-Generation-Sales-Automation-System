"""alert routing per person, alert deliveries, sign-in attempts

- alert_preferences: each person's email on/off, Telegram chat ID and alert kinds
  (no row = email on for every kind) (D-050).
- notification_deliveries: one row per alert, channel and address, retried on
  its own. Alerts already delivered keep their old record in
  notifications.channels_sent; alerts still queued at the upgrade get their
  recipients planned by the worker like new ones.
- sign_in_attempts: every sign-in attempt, for the lockout rules (D-052).

Business settings that were only in .env (business name, reply length, lead form
and comment behaviour, message prices, templates, alert routing) need no change
to the database: until an admin saves them in the dashboard, .env is used.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-04 09:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.db.base

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "alert_preferences",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("business_id", sa.String(length=36), nullable=False),
        sa.Column("email_on", sa.Boolean(), nullable=False),
        sa.Column("telegram_chat_id", sa.String(length=64), nullable=False),
        sa.Column("kinds", sa.JSON(), nullable=False),
        sa.Column("updated_at", app.db.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.business_id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "notification_deliveries",
        sa.Column("delivery_id", sa.String(length=36), nullable=False),
        sa.Column("business_id", sa.String(length=36), nullable=False),
        sa.Column("notification_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("address", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("sent_at", app.db.base.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.business_id"]),
        sa.ForeignKeyConstraint(["notification_id"], ["notifications.notification_id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("delivery_id"),
        sa.UniqueConstraint("notification_id", "channel", "address"),
    )
    op.create_index(
        op.f("ix_notification_deliveries_notification_id"), "notification_deliveries", ["notification_id"]
    )
    op.create_table(
        "sign_in_attempts",
        sa.Column("attempt_id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("ip", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("attempt_id"),
    )
    op.create_index(op.f("ix_sign_in_attempts_email_created_at"), "sign_in_attempts", ["email", "created_at"])
    op.create_index(op.f("ix_sign_in_attempts_ip_created_at"), "sign_in_attempts", ["ip", "created_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_sign_in_attempts_ip_created_at"), table_name="sign_in_attempts")
    op.drop_index(op.f("ix_sign_in_attempts_email_created_at"), table_name="sign_in_attempts")
    op.drop_table("sign_in_attempts")
    op.drop_index(op.f("ix_notification_deliveries_notification_id"), table_name="notification_deliveries")
    op.drop_table("notification_deliveries")
    op.drop_table("alert_preferences")
