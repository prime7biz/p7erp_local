"""Structured tech packs + outbound webhook endpoints (Gitnux Phase 3).

Behind tenant flags ``structured_tech_pack_v1`` and ``outbound_webhooks_v1``
(strict, default OFF). All new tenant tables ship with ``p7_tenant_isolation`` RLS.

Rollback: switch both flags off, export any rows, then ``alembic downgrade 341``.

Revision ID: 342
Revises: 341
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "342"
down_revision: Union[str, None] = "341"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RLS_POLICY_NAME = "p7_tenant_isolation"
_RLS_BYPASS = "(SELECT current_setting('app.rls_bypass', true)) = 'on'"
_RLS_SAME_TENANT = "tenant_id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::integer)"

TABLES = (
    "structured_tech_packs",
    "tech_pack_measurements",
    "tech_pack_construction_notes",
    "tech_pack_attachments",
    "outbound_webhook_endpoints",
    "outbound_webhook_deliveries",
)


def _enable_rls(table: str) -> None:
    expr = f"({_RLS_BYPASS}) OR ({_RLS_SAME_TENANT})"
    op.execute(f"DROP POLICY IF EXISTS {RLS_POLICY_NAME} ON {table}")
    op.execute(
        f"CREATE POLICY {RLS_POLICY_NAME} ON {table} AS PERMISSIVE FOR ALL USING ({expr}) WITH CHECK ({expr})"
    )
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def _disable_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {RLS_POLICY_NAME} ON {table}")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")

    op.create_table(
        "structured_tech_packs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("style_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=True),
        sa.Column("revision_of_id", sa.Integer(), nullable=True),
        sa.Column("version_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="DRAFT"),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["style_id"], ["garment_styles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["revision_of_id"], ["structured_tech_packs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "style_id", "version_no", name="uq_structured_tech_packs_tenant_style_version"
        ),
    )
    op.create_index("ix_structured_tech_packs_tenant_id", "structured_tech_packs", ["tenant_id"])
    op.create_index("ix_structured_tech_packs_style_id", "structured_tech_packs", ["style_id"])
    op.create_index("ix_structured_tech_packs_order_id", "structured_tech_packs", ["order_id"])
    op.create_index(
        "ix_structured_tech_packs_tenant_style",
        "structured_tech_packs",
        ["tenant_id", "style_id"],
    )

    op.create_table(
        "tech_pack_measurements",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("tech_pack_id", sa.Integer(), nullable=False),
        sa.Column("pom_code", sa.String(length=64), nullable=False),
        sa.Column("pom_name", sa.String(length=255), nullable=False),
        sa.Column("size_label", sa.String(length=32), nullable=False, server_default="BASE"),
        sa.Column("value_cm", sa.Numeric(12, 3), nullable=True),
        sa.Column("tolerance_cm", sa.Numeric(12, 3), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tech_pack_id"], ["structured_tech_packs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tech_pack_measurements_tenant_id", "tech_pack_measurements", ["tenant_id"])
    op.create_index("ix_tech_pack_measurements_tech_pack_id", "tech_pack_measurements", ["tech_pack_id"])

    op.create_table(
        "tech_pack_construction_notes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("tech_pack_id", sa.Integer(), nullable=False),
        sa.Column("section", sa.String(length=64), nullable=False, server_default="GENERAL"),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tech_pack_id"], ["structured_tech_packs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tech_pack_construction_notes_tenant_id", "tech_pack_construction_notes", ["tenant_id"]
    )
    op.create_index(
        "ix_tech_pack_construction_notes_tech_pack_id",
        "tech_pack_construction_notes",
        ["tech_pack_id"],
    )

    op.create_table(
        "tech_pack_attachments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("tech_pack_id", sa.Integer(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=True),
        sa.Column("storage_key", sa.String(length=512), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False, server_default="ARTWORK"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tech_pack_id"], ["structured_tech_packs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tech_pack_attachments_tenant_id", "tech_pack_attachments", ["tenant_id"])
    op.create_index("ix_tech_pack_attachments_tech_pack_id", "tech_pack_attachments", ["tech_pack_id"])

    op.create_table(
        "outbound_webhook_endpoints",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("target_url", sa.String(length=1024), nullable=False),
        sa.Column("secret", sa.String(length=255), nullable=False),
        sa.Column("event_allowlist", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_outbound_webhook_endpoints_tenant_name"),
    )
    op.create_index(
        "ix_outbound_webhook_endpoints_tenant_id", "outbound_webhook_endpoints", ["tenant_id"]
    )

    op.create_table(
        "outbound_webhook_deliveries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("endpoint_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="PENDING"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["endpoint_id"], ["outbound_webhook_endpoints.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_outbound_webhook_deliveries_tenant_id", "outbound_webhook_deliveries", ["tenant_id"]
    )
    op.create_index(
        "ix_outbound_webhook_deliveries_endpoint_id", "outbound_webhook_deliveries", ["endpoint_id"]
    )
    op.create_index(
        "ix_outbound_webhook_deliveries_event_type", "outbound_webhook_deliveries", ["event_type"]
    )
    op.create_index(
        "ix_outbound_webhook_deliveries_tenant_status",
        "outbound_webhook_deliveries",
        ["tenant_id", "status"],
    )

    for table in TABLES:
        _enable_rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        _disable_rls(table)
    op.drop_table("outbound_webhook_deliveries")
    op.drop_table("outbound_webhook_endpoints")
    op.drop_table("tech_pack_attachments")
    op.drop_table("tech_pack_construction_notes")
    op.drop_table("tech_pack_measurements")
    op.drop_table("structured_tech_packs")
