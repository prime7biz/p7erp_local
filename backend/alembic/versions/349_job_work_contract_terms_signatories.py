"""Inbound Job Work: T&C, signatories, accounts tagging, CMT order link.

Revision ID: 349
Revises: 348

Adds 11 nullable columns on ``job_work_contracts`` (already covered by tenant RLS
policy ``p7_tenant_isolation`` from migration 319):

- terms_and_conditions (JSON), payment_terms
- our/principal signatory name + designation, contract_signed_date
- cost_center_id, ar_account_id, revenue_account_id (explicit FK names)
- linked_order_id (CMT Merchandising Order link)

Rollback: ``alembic downgrade 348`` (export rows first if you need to keep T&C/tags).
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "349"
down_revision: Union[str, None] = "348"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "job_work_contracts"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.add_column(TABLE, sa.Column("terms_and_conditions", postgresql.JSON(astext_type=sa.Text()), nullable=True))
    op.add_column(TABLE, sa.Column("payment_terms", sa.String(length=255), nullable=True))
    op.add_column(TABLE, sa.Column("our_signatory_name", sa.String(length=128), nullable=True))
    op.add_column(TABLE, sa.Column("our_signatory_designation", sa.String(length=128), nullable=True))
    op.add_column(TABLE, sa.Column("principal_signatory_name", sa.String(length=128), nullable=True))
    op.add_column(TABLE, sa.Column("principal_signatory_designation", sa.String(length=128), nullable=True))
    op.add_column(TABLE, sa.Column("contract_signed_date", sa.Date(), nullable=True))
    op.add_column(TABLE, sa.Column("cost_center_id", sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column("ar_account_id", sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column("revenue_account_id", sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column("linked_order_id", sa.Integer(), nullable=True))

    op.create_foreign_key(
        "fk_job_work_contracts_cost_center_id",
        TABLE,
        "cost_centers",
        ["cost_center_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_job_work_contracts_ar_account_id",
        TABLE,
        "chart_of_accounts",
        ["ar_account_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_job_work_contracts_revenue_account_id",
        TABLE,
        "chart_of_accounts",
        ["revenue_account_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_job_work_contracts_linked_order_id",
        TABLE,
        "orders",
        ["linked_order_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_job_work_contracts_cost_center_id", TABLE, ["cost_center_id"])
    op.create_index("ix_job_work_contracts_ar_account_id", TABLE, ["ar_account_id"])
    op.create_index("ix_job_work_contracts_revenue_account_id", TABLE, ["revenue_account_id"])
    op.create_index("ix_job_work_contracts_linked_order_id", TABLE, ["linked_order_id"])


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.drop_index("ix_job_work_contracts_linked_order_id", table_name=TABLE)
    op.drop_index("ix_job_work_contracts_revenue_account_id", table_name=TABLE)
    op.drop_index("ix_job_work_contracts_ar_account_id", table_name=TABLE)
    op.drop_index("ix_job_work_contracts_cost_center_id", table_name=TABLE)
    op.drop_constraint("fk_job_work_contracts_linked_order_id", TABLE, type_="foreignkey")
    op.drop_constraint("fk_job_work_contracts_revenue_account_id", TABLE, type_="foreignkey")
    op.drop_constraint("fk_job_work_contracts_ar_account_id", TABLE, type_="foreignkey")
    op.drop_constraint("fk_job_work_contracts_cost_center_id", TABLE, type_="foreignkey")
    op.drop_column(TABLE, "linked_order_id")
    op.drop_column(TABLE, "revenue_account_id")
    op.drop_column(TABLE, "ar_account_id")
    op.drop_column(TABLE, "cost_center_id")
    op.drop_column(TABLE, "contract_signed_date")
    op.drop_column(TABLE, "principal_signatory_designation")
    op.drop_column(TABLE, "principal_signatory_name")
    op.drop_column(TABLE, "our_signatory_designation")
    op.drop_column(TABLE, "our_signatory_name")
    op.drop_column(TABLE, "payment_terms")
    op.drop_column(TABLE, "terms_and_conditions")
