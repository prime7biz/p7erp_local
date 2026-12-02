"""P1-1: generic AI prediction-outcome log (accuracy measurement).

Behind tenant flag ``ai_prediction_log_v1`` (strict, default OFF).
Table ships with ``p7_tenant_isolation`` RLS (pattern of 300/339).
Writers mirror from ``mfg.predictive_daily`` snapshot upsert only — Phase 4
delivery-forecast GETs stay read-only.

Rollback: switch the flag off, then ``alembic downgrade 339``.

Revision ID: 340
Revises: 339
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "340"
down_revision: Union[str, None] = "339"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "ai_prediction_log"
RLS_POLICY_NAME = "p7_tenant_isolation"
_RLS_BYPASS = "(SELECT current_setting('app.rls_bypass', true)) = 'on'"
_RLS_SAME_TENANT = "tenant_id = (SELECT NULLIF(current_setting('app.tenant_id', true), '')::integer)"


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
        TABLE,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("capability", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("predicted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("prediction_date", sa.Date(), nullable=False),
        sa.Column("horizon_date", sa.Date(), nullable=True),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column("prediction_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("outcome_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("outcome_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_ai_prediction_log_day",
        TABLE,
        ["tenant_id", "capability", "entity_type", "entity_id", "prediction_date"],
        unique=True,
    )
    op.create_index(
        "ix_ai_prediction_log_tenant_capability_predicted",
        TABLE,
        ["tenant_id", "capability", "predicted_at"],
    )
    _enable_rls(TABLE)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")
    _disable_rls(TABLE)
    op.drop_index("ix_ai_prediction_log_tenant_capability_predicted", table_name=TABLE)
    op.drop_index("uq_ai_prediction_log_day", table_name=TABLE)
    op.drop_table(TABLE)
