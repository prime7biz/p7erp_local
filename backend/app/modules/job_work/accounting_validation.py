"""Shared validators for inbound job work terms and accounting tags."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.ownership import ensure_owned
from app.models import Tenant
from app.models.finance import AccountGroup, ChartOfAccount, CostCenter
from app.models.job_work import JobWorkBill
from app.models.party_ledger import PartyLedger


def validate_terms_and_conditions(raw: list[str] | None) -> list[str] | None:
    """Trim and validate T&C clauses (max 50, each <= 1000, non-empty)."""
    if raw is None:
        return None
    if len(raw) > 50:
        raise HTTPException(status_code=422, detail="terms_and_conditions cannot exceed 50 clauses")
    out: list[str] = []
    for i, clause in enumerate(raw):
        text = (clause or "").strip()
        if not text:
            raise HTTPException(
                status_code=422,
                detail=f"terms_and_conditions[{i}] cannot be empty",
            )
        if len(text) > 1000:
            raise HTTPException(
                status_code=422,
                detail=f"terms_and_conditions[{i}] cannot exceed 1000 characters",
            )
        out.append(text)
    return out


async def assert_no_active_bills(db: AsyncSession, *, tenant_id: int, contract_id: int) -> None:
    """Reject accounting-tag changes once a non-cancelled bill exists."""
    row = (
        await db.execute(
            select(JobWorkBill.id)
            .where(
                JobWorkBill.tenant_id == tenant_id,
                JobWorkBill.contract_id == contract_id,
                JobWorkBill.status != "CANCELLED",
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is not None:
        raise HTTPException(
            status_code=409,
            detail="Accounting tags cannot change after a bill has been posted",
        )


async def validate_accounting_tags(
    db: AsyncSession,
    tenant: Tenant,
    *,
    cost_center_id: int | None,
    ar_account_id: int | None,
    revenue_account_id: int | None,
    customer_id: int,
) -> None:
    """Validate Cost Center / AR / Revenue overrides for a job work contract."""
    if cost_center_id is not None:
        cc = await ensure_owned(db, CostCenter, cost_center_id, tenant.id, "Cost center")
        if not bool(getattr(cc, "is_active", True)):
            raise HTTPException(status_code=400, detail="Cost center is inactive")

    if ar_account_id is not None:
        acct = await ensure_owned(db, ChartOfAccount, ar_account_id, tenant.id, "AR account")
        if not bool(acct.is_active):
            raise HTTPException(status_code=400, detail="AR account is inactive")
        if (acct.account_type or "").strip().lower() != "posting":
            raise HTTPException(status_code=400, detail="AR account must be a posting account")
        if bool(acct.is_bank_account):
            raise HTTPException(status_code=400, detail="AR account cannot be a bank account")
        grp = await db.get(AccountGroup, acct.group_id)
        if grp is None or grp.tenant_id != tenant.id:
            raise HTTPException(status_code=400, detail="AR account group not found")
        if not bool(grp.is_active):
            raise HTTPException(status_code=400, detail="AR account group is inactive")
        if not bool(grp.allow_posting):
            raise HTTPException(status_code=400, detail="AR account group does not allow posting")
        nature = (grp.nature or "").strip().lower()
        if nature not in {"asset", "assets"}:
            raise HTTPException(status_code=400, detail="AR account must be an Asset nature ledger")
        if bool(grp.is_bank_group):
            raise HTTPException(status_code=400, detail="AR account cannot be in a bank group")
        pl_rows = list(
            (
                await db.execute(
                    select(PartyLedger).where(
                        PartyLedger.tenant_id == tenant.id,
                        PartyLedger.ledger_account_id == ar_account_id,
                    )
                )
            ).scalars().all()
        )
        for pl in pl_rows:
            if (pl.party_type or "").upper() != "CUSTOMER" or pl.customer_id != customer_id:
                raise HTTPException(
                    status_code=400,
                    detail="AR account is linked to another party ledger",
                )

    if revenue_account_id is not None:
        acct = await ensure_owned(db, ChartOfAccount, revenue_account_id, tenant.id, "Revenue account")
        if not bool(acct.is_active):
            raise HTTPException(status_code=400, detail="Revenue account is inactive")
        if (acct.account_type or "").strip().lower() != "posting":
            raise HTTPException(status_code=400, detail="Revenue account must be a posting account")
        grp = await db.get(AccountGroup, acct.group_id)
        if grp is None or grp.tenant_id != tenant.id:
            raise HTTPException(status_code=400, detail="Revenue account group not found")
        if not bool(grp.is_active):
            raise HTTPException(status_code=400, detail="Revenue account group is inactive")
        if not bool(grp.allow_posting):
            raise HTTPException(status_code=400, detail="Revenue account group does not allow posting")
        nature = (grp.nature or "").strip().lower()
        if nature not in {"income", "revenue"}:
            raise HTTPException(status_code=400, detail="Revenue account must be an Income nature ledger")
