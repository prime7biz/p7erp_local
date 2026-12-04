"""Transfer inbound job work contracts to Merchandising as CMT Orders."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import today_local
from app.common.codegen import next_tenant_code
from app.common.document_history import record_doc_event
from app.common.permissions import internal_permission_granted
from app.common.tenant_feature_keys import (
    RBAC_MODE_ENFORCE,
    get_tenant_rbac_mode,
    is_tna_auto_plan_v1_enabled,
)
from app.database import safe_async_session_rollback
from app.models import Order, Role, Tenant, User
from app.models.job_work import JobWorkDeliverable
from app.models.merch import GarmentStyle, OrderFollowupAction
from app.modules.job_work.access import assert_manage, ensure_not_closed, get_contract_for_tenant
from app.modules.job_work.money import ZERO, q4
from app.modules.job_work.schemas import CmtTransferOut
from app.modules.merch.tna_auto_plan_service import _load_calendar, planned_date_from_delivery
from app.modules.orders.pipeline_service import suggest_na_steps

CMT_FOLLOWUP_STEPS: list[tuple[str, str, str, int]] = [
    ("CMT_TECH_PACK_RECV", "pre_production", "Receive Tech Pack, Spec & Pattern from Principal", 21),
    ("CMT_PP_SAMPLE", "pre_production", "Submit & Approve Size-Set / PP Sample", 16),
    ("CMT_MATERIALS_INHOUSE", "materials", "Receive Free-Issue Fabric & Trims (Job Work Ledger)", 14),
    ("CMT_CUTTING_START", "production", "Start Cutting & Lay / Shade Check", 11),
    ("CMT_SEWING_INPUT", "production", "Sewing Line Input & Pilot Run", 9),
    ("CMT_INLINE_QC", "quality", "Inline / Mid-Line Quality Inspection", 5),
    ("CMT_FINISHING_PACK", "production", "Finishing, Ironing & Packing Complete", 2),
    ("CMT_FINAL_DELIVERY", "delivery", "Final QC & Job Work Delivery Note Handover", 0),
]


def _assert_merch_access(role: Role | None, tenant: Tenant) -> None:
    mode = get_tenant_rbac_mode(tenant.feature_flags)
    if mode != RBAC_MODE_ENFORCE:
        return
    if not internal_permission_granted(role=role, permission_key="merch.access"):
        raise HTTPException(status_code=403, detail="Merchandising access is required to transfer to a CMT Order")


async def transfer_to_order(
    db: AsyncSession,
    tenant: Tenant,
    user: User,
    contract_id: int,
    role: Role | None = None,
) -> CmtTransferOut:
    try:
        assert_manage(role)
        _assert_merch_access(role, tenant)

        contract = await get_contract_for_tenant(
            db, tenant_id=tenant.id, contract_id=contract_id, for_update=True
        )
        ensure_not_closed(contract)
        status = (contract.status or "").upper()
        if status == "DRAFT":
            raise HTTPException(status_code=409, detail="Confirm the contract before transferring to a CMT Order")
        if status == "CLOSED":
            raise HTTPException(status_code=409, detail="Closed contracts cannot be transferred")

        # Idempotent replay.
        if contract.linked_order_id is not None:
            existing = await db.get(Order, contract.linked_order_id)
            if existing is not None and existing.tenant_id == tenant.id:
                return CmtTransferOut(
                    order_id=existing.id,
                    order_code=existing.order_code,
                    style_id=existing.style_id,
                    already_transferred=True,
                    followup_actions_created=0,
                )
            # Stale link — clear and recreate.
            contract.linked_order_id = None

        deliverables = list(
            (
                await db.execute(
                    select(JobWorkDeliverable).where(
                        JobWorkDeliverable.tenant_id == tenant.id,
                        JobWorkDeliverable.contract_id == contract.id,
                    )
                )
            ).scalars().all()
        )

        style: GarmentStyle | None = None
        first_style_ref = None
        style_ids = [d.style_id for d in deliverables if d.style_id is not None]
        styles_by_id: dict[int, GarmentStyle] = {}
        if style_ids:
            styles_by_id = {
                s.id: s
                for s in (
                    await db.execute(
                        select(GarmentStyle).where(
                            GarmentStyle.tenant_id == tenant.id,
                            GarmentStyle.id.in_(style_ids),
                        )
                    )
                ).scalars().all()
            }
        for d in deliverables:
            if first_style_ref is None and (d.style_ref or "").strip():
                first_style_ref = d.style_ref.strip()
            if d.style_id is not None:
                candidate = styles_by_id.get(d.style_id)
                if candidate is not None:
                    style = candidate
                    break

        if style is None:
            style_code = await next_tenant_code(
                db, model=GarmentStyle, tenant_id=tenant.id, prefix="CMT-STY-", width=4
            )
            style = GarmentStyle(
                tenant_id=tenant.id,
                style_code=style_code,
                name=(first_style_ref or contract.contract_no)[:255],
                buyer_customer_id=contract.final_customer_id or contract.customer_id,
            )
            db.add(style)
            await db.flush()
            for d in deliverables:
                if d.style_id is None:
                    d.style_id = style.id

        qty_ordered = q4(contract.qty_ordered_total)
        quantity = int(round(qty_ordered)) if qty_ordered > ZERO else None
        order_code = await next_tenant_code(db, model=Order, tenant_id=tenant.id, prefix="CMT-", width=4)
        order = Order(
            tenant_id=tenant.id,
            customer_id=contract.customer_id,
            quotation_id=None,
            style_id=style.id,
            order_code=order_code,
            style_ref=first_style_ref or style.name,
            order_date=contract.contract_date,
            delivery_date=contract.due_date,
            quantity=quantity,
            status="CONFIRMED",
            pipeline_status="ORDER_CONFIRMED",
            pipeline_na_steps=suggest_na_steps("cmt"),
            order_type="cmt",
            master_contract_id=None,
            remarks=f"CMT Order transferred from Inbound Job Work {contract.contract_no}",
        )
        db.add(order)
        await db.flush()

        for d in deliverables:
            if d.order_id is None:
                d.order_id = order.id
        contract.linked_order_id = order.id

        # Seed 8 CMT TNA / Follow-up actions.
        use_cal = is_tna_auto_plan_v1_enabled(tenant.feature_flags)
        weekend_days, overrides = await _load_calendar(db, tenant.id) if use_cal else (None, {})
        anchor = contract.due_date or contract.contract_date or today_local(tenant)
        floor = contract.contract_date or today_local(tenant)
        today = today_local(tenant)
        created = 0
        for seq, (action_type, phase, title, days_before) in enumerate(CMT_FOLLOWUP_STEPS, start=1):
            planned = planned_date_from_delivery(
                anchor,
                days_before,
                use_working_calendar=use_cal,
                weekend_days=weekend_days,
                overrides=overrides,
            )
            if planned is not None:
                if planned < floor:
                    planned = floor
                if planned < today:
                    planned = today
            db.add(
                OrderFollowupAction(
                    tenant_id=tenant.id,
                    order_id=order.id,
                    template_id=None,
                    sequence_no=seq,
                    phase=phase,
                    action_type=action_type,
                    title=title,
                    is_template_generated=False,
                    is_mandatory=False,
                    is_active=True,
                    planned_date=planned,
                    status="pending",
                    lead_time_days=days_before,
                )
            )
            created += 1

        await record_doc_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            doc_type="JOB_WORK_CONTRACT",
            doc_id=contract.id,
            event="TRANSFERRED_TO_CMT_ORDER",
            summary=f"Transferred {contract.contract_no} to CMT Order {order.order_code}",
            from_status=contract.status,
            to_status=contract.status,
            extra={"order_id": order.id, "order_code": order.order_code, "style_id": style.id},
        )
        await db.commit()
        return CmtTransferOut(
            order_id=order.id,
            order_code=order.order_code,
            style_id=style.id,
            already_transferred=False,
            followup_actions_created=created,
        )
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise
