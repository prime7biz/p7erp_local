"""Enterprise AI Phase 2: analytical spec cache version tables.

Revision ID: 347
Revises: 346

Adds ``ai_cache_version_outbox`` and ``ai_cache_module_versions`` (additive, tenant RLS).
Nothing reads them unless tenant flag ``ai_spec_cache_v1`` is on.

Rollback: ``alembic downgrade 346`` (drops both tables; they only hold cache version counters).
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "347"
down_revision: Union[str, None] = "346"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RLS_POLICY_NAME = "p7_tenant_isolation"
_RLS_BYPASS = "(SELECT current_setting('app.rls_bypass', true)) = 'on'"
_RLS_SAME_TENANT = "tenant_id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::integer)"

TENANT_TABLES = ("ai_cache_version_outbox", "ai_cache_module_versions")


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

    op.create_table(
        "ai_cache_version_outbox",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("module", sa.String(length=64), nullable=False),
        sa.Column("version_counter", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_cache_version_outbox_tenant_id", "ai_cache_version_outbox", ["tenant_id"])
    op.create_index(
        "ix_ai_cache_outbox_tenant_module", "ai_cache_version_outbox", ["tenant_id", "module", "id"]
    )

    op.create_table(
        "ai_cache_module_versions",
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("module", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("tenant_id", "module"),
    )

    for table in TENANT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")
    for table in reversed(TENANT_TABLES):
        _disable_rls(table)
    op.drop_table("ai_cache_module_versions")
    op.drop_index("ix_ai_cache_outbox_tenant_module", table_name="ai_cache_version_outbox")
    op.drop_index("ix_ai_cache_version_outbox_tenant_id", table_name="ai_cache_version_outbox")
    op.drop_table("ai_cache_version_outbox")
