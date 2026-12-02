"""Freemium Milestone 2: legal pack columns, reminders/grace, data export & offboarding.

Revision ID: 345
Revises: 344

Rollback: export new rows, then ``alembic downgrade 344``.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "345"
down_revision: Union[str, None] = "344"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RLS_POLICY_NAME = "p7_tenant_isolation"
_RLS_BYPASS = "(SELECT current_setting('app.rls_bypass', true)) = 'on'"
_RLS_SAME_TENANT = "tenant_id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::integer)"

TENANT_TABLES = (
    "tenant_data_export_jobs",
    "tenant_offboarding_requests",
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

    # --- tenants: legal pack region (nullable; existing acceptance columns reused) ---
    op.add_column("tenants", sa.Column("legal_pack_region", sa.String(length=32), nullable=True))
    op.add_column("tenants", sa.Column("legal_country_code", sa.String(length=4), nullable=True))

    # --- subscription: payment reminder + past-due grace ---
    op.add_column(
        "tenant_subscriptions",
        sa.Column("past_due_since", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "tenant_subscriptions",
        sa.Column("past_due_grace_ends_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "tenant_subscriptions",
        sa.Column("features_frozen", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "tenant_subscriptions",
        sa.Column("past_due_notified_at", sa.DateTime(), nullable=True),
    )

    # --- billing payments: one reminder per pending request ---
    op.add_column(
        "billing_payments",
        sa.Column("reminder_sent_at", sa.DateTime(), nullable=True),
    )

    # --- lawyer pack approval record (platform-scoped, not tenant RLS) ---
    op.create_table(
        "legal_pack_approvals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("pack_region", sa.String(length=32), nullable=False),
        sa.Column("pack_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="draft"),
        sa.Column("counsel_name", sa.String(length=255), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("dpa_e_accept_allowed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("signup_blocked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pack_region", "pack_version", name="uq_legal_pack_approvals_region_version"),
    )
    op.create_index("ix_legal_pack_approvals_status", "legal_pack_approvals", ["status"])

    # Seed global+other as lawyer_approved so Free signup can attach a pack until counsel expands matrix.
    op.execute(
        sa.text(
            """
            INSERT INTO legal_pack_approvals
              (pack_region, pack_version, status, counsel_name, approved_at, dpa_e_accept_allowed, signup_blocked)
            VALUES
              ('global', '2026-04-04-public-legal-suite-v1', 'lawyer_approved', 'Pending counsel matrix', CURRENT_TIMESTAMP, false, false),
              ('other', '2026-04-04-public-legal-suite-v1', 'lawyer_approved', 'Pending counsel matrix', CURRENT_TIMESTAMP, false, false),
              ('bangladesh', '2026-04-04-public-legal-suite-v1', 'draft', NULL, NULL, false, false),
              ('india', '2026-04-04-public-legal-suite-v1', 'draft', NULL, NULL, false, false),
              ('eu', '2026-04-04-public-legal-suite-v1', 'draft', NULL, NULL, false, false),
              ('usa', '2026-04-04-public-legal-suite-v1', 'draft', NULL, NULL, false, false)
            """
        )
    )

    # --- tenant data export jobs ---
    op.create_table(
        "tenant_data_export_jobs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("include_hr_sensitive", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("storage_path", sa.String(length=512), nullable=True),
        sa.Column("file_name", sa.String(length=255), nullable=True),
        sa.Column("byte_size", sa.BigInteger(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("manifest_json", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("downloaded_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tenant_data_export_jobs_tenant_id", "tenant_data_export_jobs", ["tenant_id"])
    op.create_index("ix_tenant_data_export_jobs_status", "tenant_data_export_jobs", ["status"])

    # --- offboarding requests ---
    op.create_table(
        "tenant_offboarding_requests",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("confirmation_company_code", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("reviewed_by_admin_id", sa.Integer(), sa.ForeignKey("platform_admins.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("admin_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tenant_offboarding_requests_tenant_id", "tenant_offboarding_requests", ["tenant_id"])
    op.create_index("ix_tenant_offboarding_requests_status", "tenant_offboarding_requests", ["status"])

    for table in TENANT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")

    for table in reversed(TENANT_TABLES):
        _disable_rls(table)

    op.drop_index("ix_tenant_offboarding_requests_status", table_name="tenant_offboarding_requests")
    op.drop_index("ix_tenant_offboarding_requests_tenant_id", table_name="tenant_offboarding_requests")
    op.drop_table("tenant_offboarding_requests")

    op.drop_index("ix_tenant_data_export_jobs_status", table_name="tenant_data_export_jobs")
    op.drop_index("ix_tenant_data_export_jobs_tenant_id", table_name="tenant_data_export_jobs")
    op.drop_table("tenant_data_export_jobs")

    op.drop_index("ix_legal_pack_approvals_status", table_name="legal_pack_approvals")
    op.drop_table("legal_pack_approvals")

    op.drop_column("billing_payments", "reminder_sent_at")
    op.drop_column("tenant_subscriptions", "past_due_notified_at")
    op.drop_column("tenant_subscriptions", "features_frozen")
    op.drop_column("tenant_subscriptions", "past_due_grace_ends_at")
    op.drop_column("tenant_subscriptions", "past_due_since")
    op.drop_column("tenants", "legal_country_code")
    op.drop_column("tenants", "legal_pack_region")
