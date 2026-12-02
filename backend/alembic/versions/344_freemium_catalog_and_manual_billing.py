"""Freemium catalog versions + manual billing columns (Milestone 1).

Revision ID: 344
Revises: 343
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "344"
down_revision: Union[str, None] = "343"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")

    op.create_table(
        "platform_plan_versions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="draft"),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("price_monthly_bdt", sa.Numeric(12, 2), nullable=True),
        sa.Column("price_yearly_bdt", sa.Numeric(12, 2), nullable=True),
        sa.Column("price_monthly_usd", sa.Numeric(12, 2), nullable=True),
        sa.Column("price_yearly_usd", sa.Numeric(12, 2), nullable=True),
        sa.Column("regional_prices_json", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column("lemonsqueezy_variants_json", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column("currency", sa.String(length=10), nullable=False, server_default="BDT"),
        sa.Column("max_users", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("features_included", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column("public_blurb", sa.Text(), nullable=True),
        sa.Column("cta_label", sa.String(length=64), nullable=True),
        sa.Column("cta_href", sa.String(length=255), nullable=True),
        sa.Column("comparison_bullets", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("published_by_admin_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["plan_id"], ["platform_plans.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["published_by_admin_id"],
            ["platform_admins.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "version_no", name="uq_platform_plan_versions_plan_version"),
    )
    op.create_index("ix_platform_plan_versions_plan_id", "platform_plan_versions", ["plan_id"])
    op.create_index("ix_platform_plan_versions_status", "platform_plan_versions", ["status"])

    op.add_column(
        "platform_plans",
        sa.Column("published_version_id", sa.Integer(), nullable=True),
    )
    op.add_column("platform_plans", sa.Column("price_monthly_bdt", sa.Numeric(12, 2), nullable=True))
    op.add_column("platform_plans", sa.Column("price_yearly_bdt", sa.Numeric(12, 2), nullable=True))
    op.add_column("platform_plans", sa.Column("currency", sa.String(length=10), nullable=True))
    op.add_column(
        "platform_plans",
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_foreign_key(
        "fk_platform_plans_published_version_id",
        "platform_plans",
        "platform_plan_versions",
        ["published_version_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # Idempotent backfill: one published v1 version per existing plan.
    op.execute(
        """
        INSERT INTO platform_plan_versions (
            plan_id, version_no, status, display_name,
            price_monthly_bdt, price_yearly_bdt, price_monthly_usd, price_yearly_usd,
            currency, max_users, features_included, is_public, published_at, created_at
        )
        SELECT
            p.id,
            1,
            'published',
            p.name,
            p.price_monthly_bdt,
            p.price_yearly_bdt,
            p.price_monthly_usd,
            p.price_yearly_usd,
            COALESCE(NULLIF(p.currency, ''), 'USD'),
            p.max_users,
            p.features_included,
            COALESCE(p.is_public, false),
            CURRENT_TIMESTAMP,
            CURRENT_TIMESTAMP
        FROM platform_plans p
        WHERE NOT EXISTS (
            SELECT 1 FROM platform_plan_versions v WHERE v.plan_id = p.id
        )
        """
    )
    op.execute(
        """
        UPDATE platform_plans p
        SET published_version_id = v.id
        FROM platform_plan_versions v
        WHERE v.plan_id = p.id
          AND v.version_no = 1
          AND p.published_version_id IS NULL
        """
    )

    op.add_column(
        "tenant_subscriptions",
        sa.Column("plan_version_id", sa.Integer(), nullable=True),
    )
    op.add_column("tenant_subscriptions", sa.Column("billing_country_code", sa.String(length=2), nullable=True))
    op.add_column("tenant_subscriptions", sa.Column("billing_currency", sa.String(length=10), nullable=True))
    op.add_column("tenant_subscriptions", sa.Column("seat_limit_override", sa.Integer(), nullable=True))
    op.add_column(
        "tenant_subscriptions",
        sa.Column("price_monthly_bdt_override", sa.Numeric(12, 2), nullable=True),
    )
    op.create_foreign_key(
        "fk_tenant_subscriptions_plan_version_id",
        "tenant_subscriptions",
        "platform_plan_versions",
        ["plan_version_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "lemonsqueezy_checkout_sessions",
        sa.Column("plan_version_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "lemonsqueezy_checkout_sessions",
        sa.Column("billing_cycle", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "lemonsqueezy_checkout_sessions",
        sa.Column("billing_country_code", sa.String(length=2), nullable=True),
    )
    op.add_column(
        "lemonsqueezy_checkout_sessions",
        sa.Column("billing_currency", sa.String(length=10), nullable=True),
    )
    op.create_foreign_key(
        "fk_ls_checkout_plan_version_id",
        "lemonsqueezy_checkout_sessions",
        "platform_plan_versions",
        ["plan_version_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "billing_invoices",
        sa.Column("target_plan_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("target_plan_version_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("requested_by_user_id", sa.Integer(), nullable=True),
    )
    op.add_column("billing_invoices", sa.Column("billing_cycle", sa.String(length=16), nullable=True))
    op.add_column("billing_invoices", sa.Column("billing_country_code", sa.String(length=2), nullable=True))
    op.add_column("billing_invoices", sa.Column("billing_currency", sa.String(length=10), nullable=True))
    op.create_foreign_key(
        "fk_billing_invoices_target_plan_id",
        "billing_invoices",
        "platform_plans",
        ["target_plan_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_billing_invoices_target_plan_version_id",
        "billing_invoices",
        "platform_plan_versions",
        ["target_plan_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_billing_invoices_requested_by_user_id",
        "billing_invoices",
        "users",
        ["requested_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "billing_payments",
        sa.Column("reviewed_by_admin_id", sa.Integer(), nullable=True),
    )
    op.add_column("billing_payments", sa.Column("reviewed_at", sa.DateTime(), nullable=True))
    op.add_column("billing_payments", sa.Column("rejection_reason", sa.Text(), nullable=True))
    op.add_column("billing_payments", sa.Column("request_id", sa.String(length=64), nullable=True))
    op.add_column("billing_payments", sa.Column("receiving_account_id", sa.String(length=64), nullable=True))
    op.add_column("billing_payments", sa.Column("reference_normalized", sa.String(length=255), nullable=True))
    op.create_foreign_key(
        "fk_billing_payments_reviewed_by_admin_id",
        "billing_payments",
        "platform_admins",
        ["reviewed_by_admin_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "uq_billing_payments_rail_account_norm_ref",
        "billing_payments",
        ["method", "receiving_account_id", "reference_normalized"],
        unique=True,
        postgresql_where=sa.text(
            "reference_normalized IS NOT NULL "
            "AND receiving_account_id IS NOT NULL "
            "AND lower(status) NOT IN ('rejected', 'cancelled')"
        ),
    )
    op.create_index(
        "uq_billing_payments_tenant_request_id",
        "billing_payments",
        ["tenant_id", "request_id"],
        unique=True,
        postgresql_where=sa.text("request_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")

    op.drop_index(
        "uq_billing_payments_tenant_request_id",
        table_name="billing_payments",
        postgresql_where=sa.text("request_id IS NOT NULL"),
    )
    op.drop_index(
        "uq_billing_payments_rail_account_norm_ref",
        table_name="billing_payments",
        postgresql_where=sa.text(
            "reference_normalized IS NOT NULL "
            "AND receiving_account_id IS NOT NULL "
            "AND lower(status) NOT IN ('rejected', 'cancelled')"
        ),
    )
    op.drop_constraint("fk_billing_payments_reviewed_by_admin_id", "billing_payments", type_="foreignkey")
    op.drop_column("billing_payments", "reference_normalized")
    op.drop_column("billing_payments", "receiving_account_id")
    op.drop_column("billing_payments", "request_id")
    op.drop_column("billing_payments", "rejection_reason")
    op.drop_column("billing_payments", "reviewed_at")
    op.drop_column("billing_payments", "reviewed_by_admin_id")

    op.drop_constraint("fk_billing_invoices_requested_by_user_id", "billing_invoices", type_="foreignkey")
    op.drop_constraint("fk_billing_invoices_target_plan_version_id", "billing_invoices", type_="foreignkey")
    op.drop_constraint("fk_billing_invoices_target_plan_id", "billing_invoices", type_="foreignkey")
    op.drop_column("billing_invoices", "billing_currency")
    op.drop_column("billing_invoices", "billing_country_code")
    op.drop_column("billing_invoices", "billing_cycle")
    op.drop_column("billing_invoices", "requested_by_user_id")
    op.drop_column("billing_invoices", "target_plan_version_id")
    op.drop_column("billing_invoices", "target_plan_id")

    op.drop_constraint("fk_ls_checkout_plan_version_id", "lemonsqueezy_checkout_sessions", type_="foreignkey")
    op.drop_column("lemonsqueezy_checkout_sessions", "billing_currency")
    op.drop_column("lemonsqueezy_checkout_sessions", "billing_country_code")
    op.drop_column("lemonsqueezy_checkout_sessions", "billing_cycle")
    op.drop_column("lemonsqueezy_checkout_sessions", "plan_version_id")

    op.drop_constraint("fk_tenant_subscriptions_plan_version_id", "tenant_subscriptions", type_="foreignkey")
    op.drop_column("tenant_subscriptions", "price_monthly_bdt_override")
    op.drop_column("tenant_subscriptions", "seat_limit_override")
    op.drop_column("tenant_subscriptions", "billing_currency")
    op.drop_column("tenant_subscriptions", "billing_country_code")
    op.drop_column("tenant_subscriptions", "plan_version_id")

    op.drop_constraint("fk_platform_plans_published_version_id", "platform_plans", type_="foreignkey")
    op.drop_column("platform_plans", "is_public")
    op.drop_column("platform_plans", "currency")
    op.drop_column("platform_plans", "price_yearly_bdt")
    op.drop_column("platform_plans", "price_monthly_bdt")
    op.drop_column("platform_plans", "published_version_id")

    op.drop_index("ix_platform_plan_versions_status", table_name="platform_plan_versions")
    op.drop_index("ix_platform_plan_versions_plan_id", table_name="platform_plan_versions")
    op.drop_table("platform_plan_versions")
