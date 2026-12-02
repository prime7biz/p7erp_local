"""First-run checklist: which setup steps a tenant has done, derived from real data (nothing stored)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.tenant import require_tenant
from app.database import get_db, safe_async_session_rollback
from app.models import AuditLog, Customer, StaffInvitation, Tenant, User
from app.models.costing import Item
from app.models.finance import Voucher
from app.models.hr import Employee
from app.models.inventory import Vendor
from app.models.merch import GarmentStyle, Inquiry, Order, Quotation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


class ChecklistStep(BaseModel):
    key: str
    title: str
    description: str
    href: str
    done: bool


class ChecklistOut(BaseModel):
    steps: list[ChecklistStep]
    completed: int
    total: int


# key, title, description, href, model, extra "more than N rows" threshold
_STEPS = [
    ("team", "Invite your team", "Add users and give each a role.", "/app/settings/users", User, 1),
    ("customer", "Add your first buyer", "Create a customer profile with contacts.", "/app/customers/new", Customer, 0),
    ("vendor", "Add a supplier", "Fabric, trims and service vendors for POs.", "/app/inventory/vendors", Vendor, 0),
    ("item", "Set up inventory items", "Materials you buy, store and issue.", "/app/inventory/items", Item, 0),
    ("order", "Create your first order", "Start the order → BOM → PO → production flow.", "/app/orders/new", Order, 0),
    ("voucher", "Record a voucher", "Payment, receipt or journal entry in Accounts.", "/app/accounts/vouchers", Voucher, 0),
    ("employee", "Add employees", "Needed for attendance, leave and payroll.", "/app/hr/employees", Employee, 0),
]


def _is_free_buying_house(tenant: Tenant) -> bool:
    flags = tenant.feature_flags if isinstance(tenant.feature_flags, dict) else {}
    ttype = tenant.tenant_type.value if hasattr(tenant.tenant_type, "value") else str(tenant.tenant_type)
    return flags.get("commercial_freemium_v1") is True and ttype == "buying_house"


async def _free_bh_steps(db: AsyncSession, tenant: Tenant) -> list[ChecklistStep]:
    """6 Free buying-house steps from real DB rows (no fake sample data)."""
    steps_spec = [
        ("buyer", "Add a buyer", "Create your first customer (buyer).", "/app/customers/new"),
        ("style_or_inquiry", "Create a style or inquiry", "Capture the product or buyer request.", "/app/inquiries/new"),
        ("quotation", "Prepare a quotation", "Build a costed quotation for the buyer.", "/app/quotations"),
        ("buyer_print", "Export buyer quotation", "Print or send the buyer-safe quotation copy.", "/app/quotations"),
        ("invite", "Invite a colleague", "Add a teammate (up to 3 seats on Free).", "/app/settings/users"),
        ("order", "Create your first order", "Confirm the order after quotation.", "/app/orders/new"),
    ]
    done_map: dict[str, bool] = {}

    try:
        done_map["buyer"] = bool(await db.scalar(select(exists().where(Customer.tenant_id == tenant.id))))
    except Exception:
        await safe_async_session_rollback(db)
        done_map["buyer"] = False

    try:
        has_style = bool(await db.scalar(select(exists().where(GarmentStyle.tenant_id == tenant.id))))
        has_inquiry = bool(await db.scalar(select(exists().where(Inquiry.tenant_id == tenant.id))))
        done_map["style_or_inquiry"] = has_style or has_inquiry
    except Exception:
        await safe_async_session_rollback(db)
        done_map["style_or_inquiry"] = False

    try:
        done_map["quotation"] = bool(await db.scalar(select(exists().where(Quotation.tenant_id == tenant.id))))
    except Exception:
        await safe_async_session_rollback(db)
        done_map["quotation"] = False

    try:
        pdf_logged = bool(
            await db.scalar(
                select(
                    exists().where(
                        AuditLog.tenant_id == tenant.id,
                        AuditLog.action == "QUOTATION_BUYER_PDF_GENERATED",
                    )
                )
            )
        )
        sent = bool(
            await db.scalar(
                select(exists().where(Quotation.tenant_id == tenant.id, Quotation.status == "SENT"))
            )
        )
        done_map["buyer_print"] = pdf_logged or sent
    except Exception:
        await safe_async_session_rollback(db)
        done_map["buyer_print"] = False

    try:
        user_count = int(
            (
                await db.execute(
                    select(func.count()).select_from(User).where(User.tenant_id == tenant.id, User.is_active.is_(True))
                )
            ).scalar()
            or 0
        )
        invite_count = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(StaffInvitation)
                    .where(StaffInvitation.tenant_id == tenant.id, StaffInvitation.status == "pending")
                )
            ).scalar()
            or 0
        )
        done_map["invite"] = user_count > 1 or invite_count > 0
    except Exception:
        await safe_async_session_rollback(db)
        done_map["invite"] = False

    try:
        done_map["order"] = bool(await db.scalar(select(exists().where(Order.tenant_id == tenant.id))))
    except Exception:
        await safe_async_session_rollback(db)
        done_map["order"] = False

    return [
        ChecklistStep(key=k, title=t, description=d, href=h, done=bool(done_map.get(k)))
        for k, t, d, h in steps_spec
    ]


@router.get("/checklist", response_model=ChecklistOut)
async def onboarding_checklist(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")

    if _is_free_buying_house(tenant):
        steps = await _free_bh_steps(db, tenant)
        completed = sum(1 for s in steps if s.done)
        return ChecklistOut(steps=steps, completed=completed, total=len(steps))

    steps: list[ChecklistStep] = []
    for key, title, description, href, model, threshold in _STEPS:
        try:
            if threshold:
                count = await db.scalar(
                    select(func.count()).select_from(
                        select(model.id).where(model.tenant_id == tenant.id).limit(threshold + 1).subquery()
                    )
                )
                done = int(count or 0) > threshold
            else:
                done = bool(await db.scalar(select(exists().where(model.tenant_id == tenant.id))))
        except Exception:
            logger.exception("onboarding_step_failed key=%s tenant_id=%s", key, tenant.id)
            await safe_async_session_rollback(db)
            done = False
        steps.append(ChecklistStep(key=key, title=title, description=description, href=href, done=done))
    completed = sum(1 for s in steps if s.done)
    return ChecklistOut(steps=steps, completed=completed, total=len(steps))
