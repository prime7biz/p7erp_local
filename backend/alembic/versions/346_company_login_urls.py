"""Freemium Milestone 3: company login URLs (subdomain, handoff, slug history).

Revision ID: 346
Revises: 345

Rollback: ``alembic downgrade 345``.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "346"
down_revision: Union[str, None] = "345"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RLS_POLICY_NAME = "p7_tenant_isolation"
_RLS_BYPASS = "(SELECT current_setting('app.rls_bypass', true)) = 'on'"
_RLS_SAME_TENANT = "tenant_id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::integer)"

TENANT_TABLES = (
    "login_handoff_codes",
    "login_slug_history",
)


def _enable_rls(table: str) -> None:
    expr = " OR ".join(f"({p})" for p in (_RLS_BYPASS, _RLS_SAME_TENANT))
    op.execute(f"DROP POLICY IF EXISTS {RLS_POLICY_NAME} ON {table}")
    op.execute(
        f"CREATE POLICY {RLS_POLICY_NAME} ON {table} AS PERMISSIVE FOR ALL "
        f"USING ({expr}) WITH CHECK ({expr})"
    )
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def _disable_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {RLS_POLICY_NAME} ON {table}")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")

    op.add_column("tenants", sa.Column("login_subdomain", sa.String(length=40), nullable=True))
    op.add_column("tenants", sa.Column("requested_login_subdomain", sa.String(length=40), nullable=True))
    op.create_index("uq_tenants_login_subdomain", "tenants", ["login_subdomain"], unique=True)

    op.create_table(
        "login_handoff_codes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("target_slug", sa.String(length=40), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("session_version", sa.Integer(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_hash", name="uq_login_handoff_codes_code_hash"),
    )
    op.create_index("ix_login_handoff_codes_tenant_id", "login_handoff_codes", ["tenant_id"])
    op.create_index("ix_login_handoff_codes_expires_at", "login_handoff_codes", ["expires_at"])

    op.create_table(
        "login_slug_history",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=40), nullable=False),
        sa.Column("held_until", sa.DateTime(), nullable=False),
        sa.Column("released_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_login_slug_history_tenant_id", "login_slug_history", ["tenant_id"])
    # Immutable partial unique: active holds block the slug. Expire by setting released_at (never held_until > now()).
    op.execute(
        "CREATE UNIQUE INDEX uq_login_slug_history_active_slug "
        "ON login_slug_history (slug) WHERE released_at IS NULL"
    )

    for table in TENANT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")

    for table in reversed(TENANT_TABLES):
        _disable_rls(table)

    op.execute("DROP INDEX IF EXISTS uq_login_slug_history_active_slug")
    op.drop_index("ix_login_slug_history_tenant_id", table_name="login_slug_history")
    op.drop_table("login_slug_history")

    op.drop_index("ix_login_handoff_codes_expires_at", table_name="login_handoff_codes")
    op.drop_index("ix_login_handoff_codes_tenant_id", table_name="login_handoff_codes")
    op.drop_table("login_handoff_codes")

    op.drop_index("uq_tenants_login_subdomain", table_name="tenants")
    op.drop_column("tenants", "requested_login_subdomain")
    op.drop_column("tenants", "login_subdomain")
