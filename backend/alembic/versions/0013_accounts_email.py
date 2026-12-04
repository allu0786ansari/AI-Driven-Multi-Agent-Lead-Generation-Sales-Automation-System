"""outbound_emails, user_tokens, rate_limit_hits; users.email_verified_at, password_changed_at
(Week 13, invitations and password reset by email)

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-07 10:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.db.base

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("email_verified_at", app.db.base.UTCDateTime(), nullable=True))
        batch.add_column(sa.Column("password_changed_at", app.db.base.UTCDateTime(), nullable=True))
    op.create_table(
        "outbound_emails",
        sa.Column("email_id", sa.String(length=36), nullable=False),
        sa.Column("business_id", sa.String(length=36), nullable=True),
        sa.Column("to_address", sa.String(length=320), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("body_html", sa.Text(), nullable=False),
        sa.Column("sensitive", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("sent_at", app.db.base.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.business_id"], name=op.f("fk_outbound_emails_business_id_businesses")
        ),
        sa.PrimaryKeyConstraint("email_id", name=op.f("pk_outbound_emails")),
    )
    op.create_index(op.f("ix_outbound_emails_status_next_attempt_at"), "outbound_emails", ["status", "next_attempt_at"])
    op.create_index(op.f("ix_outbound_emails_created_at"), "outbound_emails", ["created_at"])
    op.create_table(
        "user_tokens",
        sa.Column("token_id", sa.String(length=36), nullable=False),
        sa.Column("business_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("secret_hash", sa.String(length=64), nullable=False),
        sa.Column("new_email", sa.String(length=255), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("expires_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("used_at", app.db.base.UTCDateTime(), nullable=True),
        sa.Column("revoked_at", app.db.base.UTCDateTime(), nullable=True),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.business_id"], name=op.f("fk_user_tokens_business_id_businesses")
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], name=op.f("fk_user_tokens_user_id_users")),
        sa.PrimaryKeyConstraint("token_id", name=op.f("pk_user_tokens")),
    )
    op.create_index(op.f("ix_user_tokens_user_id_purpose"), "user_tokens", ["user_id", "purpose"])
    op.create_index(op.f("ix_user_tokens_secret_hash"), "user_tokens", ["secret_hash"])
    op.create_table(
        "rate_limit_hits",
        sa.Column("hit_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("key", sa.String(length=320), nullable=False),
        sa.Column("at", app.db.base.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("hit_id", name=op.f("pk_rate_limit_hits")),
    )
    op.create_index(op.f("ix_rate_limit_hits_key_at"), "rate_limit_hits", ["key", "at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_rate_limit_hits_key_at"), table_name="rate_limit_hits")
    op.drop_table("rate_limit_hits")
    op.drop_index(op.f("ix_user_tokens_secret_hash"), table_name="user_tokens")
    op.drop_index(op.f("ix_user_tokens_user_id_purpose"), table_name="user_tokens")
    op.drop_table("user_tokens")
    op.drop_index(op.f("ix_outbound_emails_created_at"), table_name="outbound_emails")
    op.drop_index(op.f("ix_outbound_emails_status_next_attempt_at"), table_name="outbound_emails")
    op.drop_table("outbound_emails")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("password_changed_at")
        batch.drop_column("email_verified_at")
