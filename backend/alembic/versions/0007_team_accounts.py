"""team accounts: businesses split from users, roles, audit log

Before: `users` was the business AND its one login; every table had `user_id`.
After:  `businesses` (the tenant, same ID as before), `users` (people with a
role, belonging to a business), every table has `business_id`, and `audit_log`.
The old login becomes the business's first admin, with the same email and
password (docs/DECISIONS.md D-041).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-02 16:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.db.base

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# table -> (nullable, indexes on (tenant, col), unique constraints on (tenant, col))
TENANT_TABLES: dict[str, tuple[bool, list[str], list[str]]] = {
    "leads": (
        False,
        ["status", "contact_phone", "instagram_scoped_id", "meta_lead_id", "nurture_next_at",
         "messenger_scoped_id", "facebook_user_id"],
        [],
    ),  # fmt: skip
    "products": (False, ["category"], ["sku"]),
    "messages": (False, [], []),
    "product_embeddings": (False, ["model"], []),
    "consent_events": (False, [], []),
    "inbound_events": (True, [], []),
    "business_settings": (False, [], []),
    "notifications": (False, ["created_at"], []),
    "lead_activity": (False, [], []),
    "meta_events": (False, [], []),
}


def _retarget(table: str, old: str, new: str, old_parent: str, new_parent: str) -> None:
    """Rename the tenant column of `table` and point its foreign key at the new parent table."""
    nullable, indexes, uniques = TENANT_TABLES[table]
    with op.batch_alter_table(table, recreate="always") as batch:
        for col in indexes:
            batch.drop_index(f"ix_{table}_{old}_{col}")
        for col in uniques:
            batch.drop_constraint(f"uq_{table}_{old}_{col}", type_="unique")
        batch.drop_constraint(f"fk_{table}_{old}_{old_parent}", type_="foreignkey")
        batch.alter_column(old, new_column_name=new, existing_type=sa.String(36), existing_nullable=nullable)
    # A second pass: batch mode cannot use the new column name in the pass that renames it.
    with op.batch_alter_table(table, recreate="always") as batch:
        batch.create_foreign_key(f"fk_{table}_{new}_{new_parent}", new_parent, [new], [new])
        for col in uniques:
            batch.create_unique_constraint(f"uq_{table}_{new}_{col}", [new, col])
        for col in indexes:
            batch.create_index(f"ix_{table}_{new}_{col}", [new, col])


def upgrade() -> None:
    op.create_table(
        "businesses",
        sa.Column("business_id", sa.String(length=36), nullable=False),
        sa.Column("business_name", sa.String(length=255), nullable=False),
        sa.Column("product_category", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("business_id", name=op.f("pk_businesses")),
    )
    op.execute(
        "INSERT INTO businesses (business_id, business_name, product_category, is_active, created_at) "
        "SELECT user_id, business_name, product_category, is_active, created_at FROM users"
    )
    for table in TENANT_TABLES:
        _retarget(table, "user_id", "business_id", "users", "businesses")

    # The old login becomes the first admin of its business (same ID, email and password).
    op.create_table(
        "team_users",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("business_id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("must_change_password", sa.Boolean(), nullable=False),
        sa.Column("token_version", sa.Integer(), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.Column("last_login_at", app.db.base.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.business_id"], name=op.f("fk_users_business_id_businesses")
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.execute(
        "INSERT INTO team_users (user_id, business_id, email, name, password_hash, role, is_active, "
        "must_change_password, token_version, created_at) "
        "SELECT user_id, user_id, email, '', password_hash, 'admin', is_active, 0, 0, created_at FROM users"
    )
    op.drop_table("users")
    op.rename_table("team_users", "users")
    with op.batch_alter_table("users") as batch:
        batch.create_index(batch.f("ix_users_business_id_role"), ["business_id", "role"])

    with op.batch_alter_table("lead_activity") as batch:
        batch.add_column(sa.Column("actor_user_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            batch.f("fk_lead_activity_actor_user_id_users"), "users", ["actor_user_id"], ["user_id"]
        )
    # Lead activity recorded by the old login belongs to that admin.
    op.execute(
        "UPDATE lead_activity SET actor_user_id = "
        "(SELECT u.user_id FROM users u WHERE u.email = lead_activity.actor)"
    )

    op.create_table(
        "audit_log",
        sa.Column("audit_id", sa.String(length=36), nullable=False),
        sa.Column("business_id", sa.String(length=36), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("actor", sa.String(length=255), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=32), nullable=True),
        sa.Column("target_id", sa.String(length=64), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("ip", sa.String(length=64), nullable=True),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["users.user_id"], name=op.f("fk_audit_log_actor_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.business_id"], name=op.f("fk_audit_log_business_id_businesses")
        ),
        sa.PrimaryKeyConstraint("audit_id", name=op.f("pk_audit_log")),
    )
    with op.batch_alter_table("audit_log") as batch:
        batch.create_index(batch.f("ix_audit_log_business_id_created_at"), ["business_id", "created_at"])
        batch.create_index(batch.f("ix_audit_log_business_id_action"), ["business_id", "action"])


def downgrade() -> None:
    """Back to one login per business: the earliest active admin of each business keeps signing in."""
    op.drop_table("audit_log")
    with op.batch_alter_table("lead_activity") as batch:
        batch.drop_constraint("fk_lead_activity_actor_user_id_users", type_="foreignkey")
        batch.drop_column("actor_user_id")

    op.create_table(
        "old_users",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("business_name", sa.String(length=255), nullable=False),
        sa.Column("product_category", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", name="pk_old_users"),
        sa.UniqueConstraint("email", name="uq_old_users_email"),
    )
    op.execute(
        "INSERT INTO old_users (user_id, email, password_hash, business_name, product_category, is_active, "
        "created_at) "
        "SELECT b.business_id, u.email, u.password_hash, b.business_name, b.product_category, b.is_active, "
        "b.created_at FROM businesses b JOIN users u ON u.user_id = ("
        "  SELECT u2.user_id FROM users u2 WHERE u2.business_id = b.business_id AND u2.role = 'admin' "
        "  ORDER BY u2.is_active DESC, u2.created_at LIMIT 1)"
    )
    op.drop_table("users")
    op.rename_table("old_users", "users")
    with op.batch_alter_table("users", recreate="always") as batch:
        batch.drop_constraint("uq_old_users_email", type_="unique")
        batch.create_unique_constraint("uq_users_email", ["email"])
    for table in TENANT_TABLES:
        _retarget(table, "business_id", "user_id", "businesses", "users")
    op.drop_table("businesses")
