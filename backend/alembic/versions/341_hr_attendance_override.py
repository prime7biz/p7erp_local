"""Month-end attendance override sheets (disaster recovery).

Behind tenant flag ``hr_month_end_attendance_override_v1`` (strict, default OFF).
Both tables ship with ``p7_tenant_isolation`` RLS (pattern of 340).

Rollback: switch the flag off, then ``alembic downgrade 340``.

Revision ID: 341
Revises: 340
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "341"
down_revision: Union[str, None] = "340"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHEETS = "hr_attendance_override_sheets"
LINES = "hr_attendance_override_lines"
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
        SHEETS,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("period_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="DRAFT"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("return_reason", sa.Text(), nullable=True),
        sa.Column("working_days_count", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("entered_by", sa.Integer(), nullable=True),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checked_by", sa.Integer(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recommended_by", sa.Integer(), nullable=True),
        sa.Column("recommended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deactivated_by", sa.Integer(), nullable=True),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("class1_approval_status", sa.String(length=24), nullable=True),
        sa.Column("class1_approved_by", sa.Integer(), nullable=True),
        sa.Column("class1_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("class1_rejection_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["period_id"], ["hr_payroll_periods.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["entered_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["checked_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["recommended_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["deactivated_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["class1_approved_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "period_id", name="uq_hr_attendance_override_sheets_tenant_period"),
    )
    op.create_index("ix_hr_attendance_override_sheets_tenant_id", SHEETS, ["tenant_id"])
    op.create_index("ix_hr_attendance_override_sheets_period_id", SHEETS, ["period_id"])
    op.create_index("ix_hr_attendance_override_sheets_tenant_status", SHEETS, ["tenant_id", "status"])
    op.create_index(
        "ix_hr_attendance_override_sheets_tenant_class1", SHEETS, ["tenant_id", "class1_approval_status"]
    )
    op.create_table(
        LINES,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("sheet_id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("working_days_in_window", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("absent_days", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("ot_hours", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sheet_id"], ["hr_attendance_override_sheets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["employee_id"], ["hr_employees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "sheet_id", "employee_id", name="uq_hr_attendance_override_lines_row"),
    )
    op.create_index("ix_hr_attendance_override_lines_tenant_id", LINES, ["tenant_id"])
    op.create_index("ix_hr_attendance_override_lines_sheet_id", LINES, ["sheet_id"])
    op.create_index("ix_hr_attendance_override_lines_tenant_sheet", LINES, ["tenant_id", "sheet_id"])
    op.create_index("ix_hr_attendance_override_lines_employee_id", LINES, ["employee_id"])
    _enable_rls(SHEETS)
    _enable_rls(LINES)


def downgrade() -> None:
    _disable_rls(LINES)
    _disable_rls(SHEETS)
    op.drop_table(LINES)
    op.drop_table(SHEETS)