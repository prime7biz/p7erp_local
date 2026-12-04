"""Production-scoped read-only lookups for inbound job work forms."""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.ownership import ensure_owned
from app.common.pagination import clamp_page_size
from app.models import Tenant
from app.models.costing import Item
from app.models.customer import Customer
from app.models.finance import AccountGroup, ChartOfAccount, CostCenter
from app.models.merch import GarmentStyle
from app.models.party_ledger import PartyLedger
from app.modules.job_work.schemas import LookupOptionOut

AccountKind = Literal["cash_bank", "receivable", "revenue"]


def _clamp(limit: int, offset: int) -> tuple[int, int]:
    return min(clamp_page_size(limit), 100), max(0, offset)


async def lookup_customers(
    db: AsyncSession,
    tenant: Tenant,
    *,
    q: str | None,
    limit: int,
    offset: int,
    id: int | None = None,
) -> tuple[int, list[LookupOptionOut]]:
    limit, offset = _clamp(limit, offset)
    if id is not None:
        row = await ensure_owned(db, Customer, id, tenant.id, "Customer")
        return 1, [LookupOptionOut(id=row.id, code=row.customer_code, name=row.name)]
    stmt = select(Customer).where(Customer.tenant_id == tenant.id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Customer.name.ilike(like), Customer.customer_code.ilike(like)))
    total = (
        await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
    ).scalar_one()
    rows = (
        await db.execute(stmt.order_by(Customer.name.asc()).limit(limit).offset(offset))
    ).scalars().all()
    return int(total), [LookupOptionOut(id=r.id, code=r.customer_code, name=r.name) for r in rows]


async def lookup_items(
    db: AsyncSession,
    tenant: Tenant,
    *,
    q: str | None,
    limit: int,
    offset: int,
    id: int | None = None,
) -> tuple[int, list[LookupOptionOut]]:
    limit, offset = _clamp(limit, offset)
    if id is not None:
        row = await ensure_owned(db, Item, id, tenant.id, "Item")
        return 1, [LookupOptionOut(id=row.id, code=row.item_code, name=row.name)]
    stmt = select(Item).where(Item.tenant_id == tenant.id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Item.name.ilike(like), Item.item_code.ilike(like)))
    total = (
        await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
    ).scalar_one()
    rows = (await db.execute(stmt.order_by(Item.name.asc()).limit(limit).offset(offset))).scalars().all()
    return int(total), [LookupOptionOut(id=r.id, code=r.item_code, name=r.name) for r in rows]


async def lookup_styles(
    db: AsyncSession,
    tenant: Tenant,
    *,
    q: str | None,
    limit: int,
    offset: int,
    id: int | None = None,
) -> tuple[int, list[LookupOptionOut]]:
    limit, offset = _clamp(limit, offset)
    if id is not None:
        row = await ensure_owned(db, GarmentStyle, id, tenant.id, "Style")
        return 1, [LookupOptionOut(id=row.id, code=row.style_code, name=row.name)]
    stmt = select(GarmentStyle).where(GarmentStyle.tenant_id == tenant.id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(GarmentStyle.name.ilike(like), GarmentStyle.style_code.ilike(like)))
    total = (
        await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
    ).scalar_one()
    rows = (
        await db.execute(stmt.order_by(GarmentStyle.name.asc()).limit(limit).offset(offset))
    ).scalars().all()
    return int(total), [LookupOptionOut(id=r.id, code=r.style_code, name=r.name) for r in rows]


async def lookup_cost_centers(
    db: AsyncSession,
    tenant: Tenant,
    *,
    q: str | None,
    limit: int,
    offset: int,
    id: int | None = None,
) -> tuple[int, list[LookupOptionOut]]:
    limit, offset = _clamp(limit, offset)
    if id is not None:
        row = await ensure_owned(db, CostCenter, id, tenant.id, "Cost center")
        return 1, [LookupOptionOut(id=row.id, code=row.center_code, name=row.name)]
    stmt = select(CostCenter).where(
        CostCenter.tenant_id == tenant.id,
        CostCenter.is_active.is_(True),
    )
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(CostCenter.name.ilike(like), CostCenter.center_code.ilike(like)))
    total = (
        await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
    ).scalar_one()
    rows = (
        await db.execute(stmt.order_by(CostCenter.name.asc()).limit(limit).offset(offset))
    ).scalars().all()
    return int(total), [LookupOptionOut(id=r.id, code=r.center_code, name=r.name) for r in rows]


def _is_cash_bank(acct: ChartOfAccount, grp: AccountGroup | None) -> bool:
    if bool(acct.is_bank_account):
        return True
    if grp and bool(grp.is_bank_group):
        return True
    code = ((grp.code if grp else "") or "").lower()
    name = (acct.name or "").lower()
    gname = ((grp.name if grp else "") or "").lower()
    return any(k in code or k in name or k in gname for k in ("cash", "bank"))


async def lookup_accounts(
    db: AsyncSession,
    tenant: Tenant,
    *,
    kind: AccountKind,
    q: str | None,
    limit: int,
    offset: int,
    id: int | None = None,
    customer_id: int | None = None,
) -> tuple[int, list[LookupOptionOut]]:
    limit, offset = _clamp(limit, offset)
    if kind not in {"cash_bank", "receivable", "revenue"}:
        raise HTTPException(status_code=422, detail="kind must be cash_bank, receivable, or revenue")
    if customer_id is not None:
        await ensure_owned(db, Customer, customer_id, tenant.id, "Customer")

    if id is not None:
        row = await ensure_owned(db, ChartOfAccount, id, tenant.id, "Account")
        return 1, [LookupOptionOut(id=row.id, code=row.account_number, name=row.name)]

    stmt = (
        select(ChartOfAccount, AccountGroup)
        .join(AccountGroup, AccountGroup.id == ChartOfAccount.group_id)
        .where(
            ChartOfAccount.tenant_id == tenant.id,
            AccountGroup.tenant_id == tenant.id,
            ChartOfAccount.is_active.is_(True),
            AccountGroup.is_active.is_(True),
            AccountGroup.allow_posting.is_(True),
            func.lower(ChartOfAccount.account_type) == "posting",
        )
    )
    if kind == "cash_bank":
        stmt = stmt.where(func.lower(AccountGroup.nature).in_(("asset", "assets")))
    elif kind == "receivable":
        stmt = stmt.where(
            func.lower(AccountGroup.nature).in_(("asset", "assets")),
            ChartOfAccount.is_bank_account.is_(False),
            AccountGroup.is_bank_group.is_(False),
        )
    else:
        stmt = stmt.where(func.lower(AccountGroup.nature).in_(("income", "revenue")))

    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(ChartOfAccount.name.ilike(like), ChartOfAccount.account_number.ilike(like))
        )

    # Party ledger filter for receivable.
    if kind == "receivable":
        pl_sub = select(PartyLedger.ledger_account_id).where(PartyLedger.tenant_id == tenant.id)
        if customer_id is not None:
            # Exclude accounts that have ANY party_ledger row that is not this customer.
            bad = select(PartyLedger.ledger_account_id).where(
                PartyLedger.tenant_id == tenant.id,
                ~(
                    (PartyLedger.party_type == "CUSTOMER")
                    & (PartyLedger.customer_id == customer_id)
                ),
            )
            stmt = stmt.where(~ChartOfAccount.id.in_(bad))
        else:
            stmt = stmt.where(~ChartOfAccount.id.in_(pl_sub))

    rows_all = list((await db.execute(stmt.order_by(ChartOfAccount.name.asc()))).all())
    filtered: list[tuple[ChartOfAccount, AccountGroup]] = []
    for acct, grp in rows_all:
        if kind == "cash_bank" and not _is_cash_bank(acct, grp):
            continue
        filtered.append((acct, grp))

    total = len(filtered)
    page = filtered[offset : offset + limit]
    return total, [
        LookupOptionOut(id=acct.id, code=acct.account_number, name=acct.name) for acct, _grp in page
    ]
