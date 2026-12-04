"""Create / update / confirm / list inbound job work contracts."""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import today_local
from app.common.codegen import next_tenant_code
from app.common.document_history import record_doc_event
from app.common.ownership import ensure_owned
from app.common.pagination import clamp_page_size
from app.database import safe_async_session_rollback
from app.models import Role, Tenant, User
from app.models.costing import Item
from app.models.customer import Customer
from app.models.finance import ChartOfAccount, CostCenter
from app.models.job_work import JobWorkBill, JobWorkContract, JobWorkDeliverable, JobWorkMaterial
from app.models.material_control_alloc import JobWorkBondTransferLine
from app.modules.job_work.access import assert_bill
from app.modules.job_work.accounting_validation import (
    assert_no_active_bills,
    validate_accounting_tags,
    validate_terms_and_conditions,
)
from app.modules.job_work.money import ZERO, money2, q4, rate6, s2, s4
from app.modules.job_work.schemas import AccountingUpdate, ContractCreate, ContractUpdate
from app.modules.job_work.serializers import detail_out, list_item


def _require_process(*, cutting: bool, sewing: bool, finishing: bool) -> None:
    if not (cutting or sewing or finishing):
        raise HTTPException(status_code=400, detail="Select at least one process: cutting, sewing, or finishing")


def _accounting_tags_present(body: ContractCreate | ContractUpdate | AccountingUpdate) -> bool:
    return any(
        getattr(body, name, None) is not None
        for name in ("cost_center_id", "ar_account_id", "revenue_account_id")
    )


def _accounting_tags_changing(body: ContractUpdate | AccountingUpdate, contract: JobWorkContract) -> bool:
    fields = getattr(body, "model_fields_set", set()) or set()
    for name in ("cost_center_id", "ar_account_id", "revenue_account_id"):
        if name in fields and getattr(body, name) != getattr(contract, name):
            return True
    return False


async def _load_children(db: AsyncSession, tenant_id: int, contract_id: int):
    deliverables = (
        await db.execute(
            select(JobWorkDeliverable).where(
                JobWorkDeliverable.tenant_id == tenant_id,
                JobWorkDeliverable.contract_id == contract_id,
            )
        )
    ).scalars().all()
    materials = (
        await db.execute(
            select(JobWorkMaterial).where(
                JobWorkMaterial.tenant_id == tenant_id,
                JobWorkMaterial.contract_id == contract_id,
            )
        )
    ).scalars().all()
    return list(deliverables), list(materials)


async def _account_label(db: AsyncSession, tenant_id: int, account_id: int | None) -> str | None:
    if account_id is None:
        return None
    acct = await db.get(ChartOfAccount, account_id)
    if acct is None or acct.tenant_id != tenant_id:
        return None
    return f"{acct.account_number} — {acct.name}".strip(" —")


async def _default_system_label(db: AsyncSession, tenant_id: int, mapping_key: str) -> str | None:
    try:
        from app.modules.finance.system_coa_seeding_service import resolve_system_ledger

        aid = await resolve_system_ledger(db, tenant_id, mapping_key)
        return await _account_label(db, tenant_id, aid)
    except Exception:
        return None


async def get_detail(db: AsyncSession, tenant: Tenant, contract_id: int):
    from app.modules.job_work.access import get_contract_for_tenant

    contract = await get_contract_for_tenant(db, tenant_id=tenant.id, contract_id=contract_id)
    customer = await db.get(Customer, contract.customer_id)
    if customer and customer.tenant_id != tenant.id:
        customer = None
    deliverables, materials = await _load_children(db, tenant.id, contract.id)

    item_ids = {m.item_id for m in materials}
    item_labels: dict[int, tuple[str | None, str | None]] = {}
    if item_ids:
        for it in (
            await db.execute(select(Item).where(Item.tenant_id == tenant.id, Item.id.in_(item_ids)))
        ).scalars().all():
            item_labels[it.id] = (it.item_code, it.name)

    cost_center_label = None
    if contract.cost_center_id is not None:
        cc = await db.get(CostCenter, contract.cost_center_id)
        if cc and cc.tenant_id == tenant.id:
            cost_center_label = f"{cc.center_code} — {cc.name}"

    ar_account_label = await _account_label(db, tenant.id, contract.ar_account_id)
    revenue_account_label = await _account_label(db, tenant.id, contract.revenue_account_id)
    default_ar_account_label = await _default_system_label(db, tenant.id, "ACCOUNTS_RECEIVABLE_TRADE")
    default_revenue_account_label = await _default_system_label(db, tenant.id, "SERVICE_REVENUE")

    linked_order_code = None
    linked_style_id = None
    if contract.linked_order_id is not None:
        from app.models import Order

        order = await db.get(Order, contract.linked_order_id)
        if order and order.tenant_id == tenant.id:
            linked_order_code = order.order_code
            linked_style_id = order.style_id
    if linked_style_id is None:
        for d in deliverables:
            if d.style_id is not None:
                linked_style_id = d.style_id
                break

    active_bill = (
        await db.execute(
            select(JobWorkBill.id)
            .where(
                JobWorkBill.tenant_id == tenant.id,
                JobWorkBill.contract_id == contract.id,
                JobWorkBill.status != "CANCELLED",
            )
            .limit(1)
        )
    ).scalar_one_or_none()

    return detail_out(
        contract,
        customer=customer,
        deliverables=deliverables,
        materials=materials,
        item_labels=item_labels,
        cost_center_label=cost_center_label,
        ar_account_label=ar_account_label,
        revenue_account_label=revenue_account_label,
        default_ar_account_label=default_ar_account_label,
        default_revenue_account_label=default_revenue_account_label,
        has_active_bills=active_bill is not None,
        linked_order_code=linked_order_code,
        linked_style_id=linked_style_id,
    )


async def list_contracts(
    db: AsyncSession,
    tenant: Tenant,
    *,
    status: str | None,
    q: str | None,
    limit: int,
    offset: int,
):
    limit = clamp_page_size(limit)
    offset = max(0, offset)
    stmt = select(JobWorkContract).where(JobWorkContract.tenant_id == tenant.id)
    if status:
        stmt = stmt.where(JobWorkContract.status == status.strip().upper())
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.outerjoin(Customer, Customer.id == JobWorkContract.customer_id).where(
            (JobWorkContract.contract_no.ilike(like)) | (Customer.name.ilike(like))
        )
    total = (
        await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
    ).scalar_one()
    rows = (
        await db.execute(stmt.order_by(JobWorkContract.id.desc()).limit(limit).offset(offset))
    ).scalars().all()
    cust_ids = {r.customer_id for r in rows}
    customers = {}
    if cust_ids:
        for c in (
            await db.execute(
                select(Customer).where(Customer.tenant_id == tenant.id, Customer.id.in_(cust_ids))
            )
        ).scalars().all():
            customers[c.id] = c
    return total, [list_item(r, customers.get(r.customer_id)) for r in rows]


async def create_contract(
    db: AsyncSession,
    tenant: Tenant,
    user: User,
    body: ContractCreate,
    role: Role | None = None,
):
    try:
        if _accounting_tags_present(body):
            assert_bill(role)

        await ensure_owned(db, Customer, body.customer_id, tenant.id, "Customer")
        _require_process(cutting=body.do_cutting, sewing=body.do_sewing, finishing=body.do_finishing)
        cm = money2(body.cm_rate, field="cm_rate")
        if cm <= ZERO:
            raise HTTPException(status_code=400, detail="cm_rate must be greater than zero")
        currency = (body.currency or tenant.base_currency or "BDT").strip().upper()[:10] or "BDT"
        base = (tenant.base_currency or "BDT").strip().upper()[:10] or "BDT"
        fx = rate6(body.exchange_rate_default or "1")
        if currency == base and fx != rate6("1"):
            fx = rate6("1")
        if currency != base and fx <= ZERO:
            raise HTTPException(status_code=400, detail="exchange_rate_default is required for foreign currency")
        vat = money2(body.vat_rate_pct or "0", field="vat_rate_pct")
        if vat < ZERO:
            raise HTTPException(status_code=400, detail="vat_rate_pct cannot be negative")

        terms = validate_terms_and_conditions(body.terms_and_conditions)
        await validate_accounting_tags(
            db,
            tenant,
            cost_center_id=body.cost_center_id,
            ar_account_id=body.ar_account_id,
            revenue_account_id=body.revenue_account_id,
            customer_id=body.customer_id,
        )

        from app.models import MasterContract, Order, ProformaInvoice
        from app.modules.material_control.style_tagging import resolve_style_colorway

        for m in body.materials:
            await ensure_owned(db, Item, m.item_id, tenant.id, "Item")
            await resolve_style_colorway(db, tenant_id=tenant.id, style_id=m.style_id, colorway_id=m.colorway_id)
            if q4(m.consumption_per_unit, field="consumption_per_unit") < ZERO:
                raise HTTPException(status_code=400, detail="consumption_per_unit cannot be negative")
            if q4(m.qty_planned, field="qty_planned") < ZERO:
                raise HTTPException(status_code=400, detail="qty_planned cannot be negative")
        for dline in body.deliverables:
            await resolve_style_colorway(
                db, tenant_id=tenant.id, style_id=dline.style_id, colorway_id=dline.colorway_id
            )
            if dline.order_id is not None:
                await ensure_owned(db, Order, dline.order_id, tenant.id, "Order")
            if q4(dline.qty_ordered, field="qty_ordered") < ZERO:
                raise HTTPException(status_code=400, detail="qty_ordered cannot be negative")
        if body.final_customer_id is not None:
            await ensure_owned(db, Customer, body.final_customer_id, tenant.id, "Customer")
        if body.master_contract_id is not None:
            await ensure_owned(db, MasterContract, body.master_contract_id, tenant.id, "Master contract")
        if body.proforma_invoice_id is not None:
            await ensure_owned(db, ProformaInvoice, body.proforma_invoice_id, tenant.id, "Proforma invoice")

        contract_no = await next_tenant_code(
            db, model=JobWorkContract, tenant_id=tenant.id, prefix="JW-", width=4
        )
        ordered_total = ZERO
        for dline in body.deliverables:
            ordered_total += q4(dline.qty_ordered, field="qty_ordered")

        contract = JobWorkContract(
            tenant_id=tenant.id,
            contract_no=contract_no,
            customer_id=body.customer_id,
            final_customer_id=body.final_customer_id,
            final_customer_name=(body.final_customer_name or "").strip() or None,
            master_contract_id=body.master_contract_id,
            proforma_invoice_id=body.proforma_invoice_id,
            principal_ud_ref=(body.principal_ud_ref or "").strip() or None,
            status="DRAFT",
            cm_rate=s2(cm),
            currency=currency,
            exchange_rate_default=str(fx),
            vat_rate_pct=s2(vat),
            do_cutting=bool(body.do_cutting),
            do_sewing=bool(body.do_sewing),
            do_finishing=bool(body.do_finishing),
            location_label=(body.location_label or "").strip() or None,
            contract_date=body.contract_date or today_local(tenant),
            due_date=body.due_date,
            notes=(body.notes or "").strip() or None,
            terms_and_conditions=terms,
            payment_terms=(body.payment_terms or "").strip() or None,
            our_signatory_name=(body.our_signatory_name or "").strip() or None,
            our_signatory_designation=(body.our_signatory_designation or "").strip() or None,
            principal_signatory_name=(body.principal_signatory_name or "").strip() or None,
            principal_signatory_designation=(body.principal_signatory_designation or "").strip() or None,
            contract_signed_date=body.contract_signed_date,
            cost_center_id=body.cost_center_id,
            ar_account_id=body.ar_account_id,
            revenue_account_id=body.revenue_account_id,
            qty_ordered_total=s4(ordered_total),
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        db.add(contract)
        await db.flush()

        for dline in body.deliverables:
            qty = q4(dline.qty_ordered, field="qty_ordered")
            db.add(
                JobWorkDeliverable(
                    tenant_id=tenant.id,
                    contract_id=contract.id,
                    style_ref=(dline.style_ref or "").strip() or None,
                    color=(dline.color or "").strip() or None,
                    size=(dline.size or "").strip() or None,
                    style_id=dline.style_id,
                    colorway_id=dline.colorway_id,
                    order_id=dline.order_id,
                    qty_ordered=s4(qty),
                    notes=(dline.notes or "").strip() or None,
                )
            )
        for m in body.materials:
            db.add(
                JobWorkMaterial(
                    tenant_id=tenant.id,
                    contract_id=contract.id,
                    item_id=m.item_id,
                    style_id=m.style_id,
                    colorway_id=m.colorway_id,
                    consumption_per_unit=s4(q4(m.consumption_per_unit, field="consumption_per_unit")),
                    qty_planned=s4(q4(m.qty_planned, field="qty_planned")),
                    notes=(m.notes or "").strip() or None,
                )
            )
        await db.flush()
        await record_doc_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            doc_type="JOB_WORK_CONTRACT",
            doc_id=contract.id,
            event="CREATED",
            summary=f"Created job work {contract.contract_no}",
            to_status="DRAFT",
        )
        await db.commit()
        return await get_detail(db, tenant, contract.id)
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise


async def update_contract(
    db: AsyncSession,
    tenant: Tenant,
    user: User,
    contract_id: int,
    body: ContractUpdate,
    role: Role | None = None,
):
    from app.modules.job_work.access import ensure_not_closed, get_contract_for_tenant
    from app.common.tenant_feature_keys import is_material_inbound_v2_enabled
    from app.models import MasterContract, Order, ProformaInvoice
    from app.modules.material_control.style_tagging import resolve_style_colorway

    try:
        contract = await get_contract_for_tenant(db, tenant_id=tenant.id, contract_id=contract_id, for_update=True)
        ensure_not_closed(contract)
        if (contract.status or "").upper() not in {"DRAFT", "CONFIRMED"}:
            raise HTTPException(status_code=409, detail="Only DRAFT or CONFIRMED contracts can be edited")

        fields = body.model_fields_set

        if _accounting_tags_changing(body, contract):
            assert_bill(role)
            await assert_no_active_bills(db, tenant_id=tenant.id, contract_id=contract.id)

        if q4(contract.qty_billed) > ZERO and body.currency is not None:
            if body.currency.strip().upper() != (contract.currency or "").upper():
                raise HTTPException(status_code=409, detail="Currency cannot change after the first bill")

        cutting = body.do_cutting if body.do_cutting is not None else bool(contract.do_cutting)
        sewing = body.do_sewing if body.do_sewing is not None else bool(contract.do_sewing)
        finishing = body.do_finishing if body.do_finishing is not None else bool(contract.do_finishing)
        _require_process(cutting=cutting, sewing=sewing, finishing=finishing)

        if body.cm_rate is not None:
            cm = money2(body.cm_rate, field="cm_rate")
            if cm <= ZERO:
                raise HTTPException(status_code=400, detail="cm_rate must be greater than zero")
        if body.vat_rate_pct is not None:
            vat = money2(body.vat_rate_pct, field="vat_rate_pct")
            if vat < ZERO:
                raise HTTPException(status_code=400, detail="vat_rate_pct cannot be negative")

        if "terms_and_conditions" in fields:
            terms = validate_terms_and_conditions(body.terms_and_conditions)
        else:
            terms = None

        next_cc = body.cost_center_id if "cost_center_id" in fields else contract.cost_center_id
        next_ar = body.ar_account_id if "ar_account_id" in fields else contract.ar_account_id
        next_rev = body.revenue_account_id if "revenue_account_id" in fields else contract.revenue_account_id
        if _accounting_tags_changing(body, contract) or (
            next_cc is not None or next_ar is not None or next_rev is not None
        ):
            # Re-validate whenever tags are present after the update.
            if any(v is not None for v in (next_cc, next_ar, next_rev)) and (
                "cost_center_id" in fields or "ar_account_id" in fields or "revenue_account_id" in fields
            ):
                await validate_accounting_tags(
                    db,
                    tenant,
                    cost_center_id=next_cc,
                    ar_account_id=next_ar,
                    revenue_account_id=next_rev,
                    customer_id=contract.customer_id,
                )

        if body.deliverables is not None:
            if (contract.status or "").upper() != "DRAFT":
                raise HTTPException(status_code=409, detail="Deliverables can only be replaced while DRAFT")
            for dline in body.deliverables:
                await resolve_style_colorway(
                    db, tenant_id=tenant.id, style_id=dline.style_id, colorway_id=dline.colorway_id
                )
                if dline.order_id is not None:
                    await ensure_owned(db, Order, dline.order_id, tenant.id, "Order")
                if q4(dline.qty_ordered, field="qty_ordered") < ZERO:
                    raise HTTPException(status_code=400, detail="qty_ordered cannot be negative")

        if body.materials is not None:
            if (contract.status or "").upper() != "DRAFT":
                raise HTTPException(status_code=409, detail="Materials can only be replaced while DRAFT")
            existing_m = list(
                (
                    await db.execute(
                        select(JobWorkMaterial).where(
                            JobWorkMaterial.tenant_id == tenant.id,
                            JobWorkMaterial.contract_id == contract.id,
                        )
                    )
                ).scalars().all()
            )
            existing_ids = [m.id for m in existing_m]
            if existing_ids:
                bond_ref = (
                    await db.execute(
                        select(JobWorkBondTransferLine.id)
                        .where(
                            JobWorkBondTransferLine.tenant_id == tenant.id,
                            JobWorkBondTransferLine.material_id.in_(existing_ids),
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if bond_ref is not None:
                    raise HTTPException(
                        status_code=409,
                        detail="Cannot replace materials referenced by a bond transfer",
                    )
            for m in body.materials:
                await ensure_owned(db, Item, m.item_id, tenant.id, "Item")
                await resolve_style_colorway(
                    db, tenant_id=tenant.id, style_id=m.style_id, colorway_id=m.colorway_id
                )
                if q4(m.consumption_per_unit, field="consumption_per_unit") < ZERO:
                    raise HTTPException(status_code=400, detail="consumption_per_unit cannot be negative")
                if q4(m.qty_planned, field="qty_planned") < ZERO:
                    raise HTTPException(status_code=400, detail="qty_planned cannot be negative")

        if "final_customer_id" in fields and body.final_customer_id is not None:
            await ensure_owned(db, Customer, body.final_customer_id, tenant.id, "Customer")
        if "master_contract_id" in fields and body.master_contract_id is not None:
            await ensure_owned(db, MasterContract, body.master_contract_id, tenant.id, "Master contract")
        if "proforma_invoice_id" in fields and body.proforma_invoice_id is not None:
            await ensure_owned(db, ProformaInvoice, body.proforma_invoice_id, tenant.id, "Proforma invoice")

        # material_inbound_v2: CONFIRMED contracts cannot clear final buyer.
        if (contract.status or "").upper() == "CONFIRMED" and is_material_inbound_v2_enabled(tenant.feature_flags):
            next_fc_id = body.final_customer_id if "final_customer_id" in fields else contract.final_customer_id
            next_fc_name = (
                (body.final_customer_name or "").strip() or None
                if "final_customer_name" in fields
                else (contract.final_customer_name or "").strip() or None
            )
            if not next_fc_id and not next_fc_name:
                raise HTTPException(
                    status_code=409,
                    detail="Final customer (buyer) is required when Material Inbound v2 is on",
                )

        # Apply scalar fields (model_fields_set clearing).
        if body.cm_rate is not None:
            contract.cm_rate = s2(money2(body.cm_rate, field="cm_rate"))
        if body.currency is not None and q4(contract.qty_billed) <= ZERO:
            contract.currency = body.currency.strip().upper()[:10] or contract.currency
        if body.exchange_rate_default is not None:
            fx = rate6(body.exchange_rate_default)
            base = (tenant.base_currency or "BDT").strip().upper()[:10] or "BDT"
            cur = (contract.currency or base).upper()
            if cur == base:
                fx = rate6("1")
            elif fx <= ZERO:
                raise HTTPException(status_code=400, detail="exchange_rate_default is required for foreign currency")
            contract.exchange_rate_default = str(fx)
        if body.vat_rate_pct is not None:
            contract.vat_rate_pct = s2(money2(body.vat_rate_pct, field="vat_rate_pct"))
        contract.do_cutting = cutting
        contract.do_sewing = sewing
        contract.do_finishing = finishing

        if "location_label" in fields:
            contract.location_label = (body.location_label or "").strip() or None
        if "contract_date" in fields:
            contract.contract_date = body.contract_date
        if "due_date" in fields:
            contract.due_date = body.due_date
        if "notes" in fields:
            contract.notes = (body.notes or "").strip() or None
        if "final_customer_id" in fields:
            contract.final_customer_id = body.final_customer_id
        if "final_customer_name" in fields:
            contract.final_customer_name = (body.final_customer_name or "").strip() or None
        if "master_contract_id" in fields:
            contract.master_contract_id = body.master_contract_id
        if "proforma_invoice_id" in fields:
            contract.proforma_invoice_id = body.proforma_invoice_id
        if "principal_ud_ref" in fields:
            contract.principal_ud_ref = (body.principal_ud_ref or "").strip() or None
        if "terms_and_conditions" in fields:
            contract.terms_and_conditions = terms
        if "payment_terms" in fields:
            contract.payment_terms = (body.payment_terms or "").strip() or None
        if "our_signatory_name" in fields:
            contract.our_signatory_name = (body.our_signatory_name or "").strip() or None
        if "our_signatory_designation" in fields:
            contract.our_signatory_designation = (body.our_signatory_designation or "").strip() or None
        if "principal_signatory_name" in fields:
            contract.principal_signatory_name = (body.principal_signatory_name or "").strip() or None
        if "principal_signatory_designation" in fields:
            contract.principal_signatory_designation = (body.principal_signatory_designation or "").strip() or None
        if "contract_signed_date" in fields:
            contract.contract_signed_date = body.contract_signed_date
        if "cost_center_id" in fields:
            contract.cost_center_id = body.cost_center_id
        if "ar_account_id" in fields:
            contract.ar_account_id = body.ar_account_id
        if "revenue_account_id" in fields:
            contract.revenue_account_id = body.revenue_account_id

        if body.deliverables is not None:
            existing = (
                await db.execute(
                    select(JobWorkDeliverable).where(
                        JobWorkDeliverable.tenant_id == tenant.id,
                        JobWorkDeliverable.contract_id == contract.id,
                    )
                )
            ).scalars().all()
            for row in existing:
                await db.delete(row)
            ordered_total = ZERO
            for dline in body.deliverables:
                qty = q4(dline.qty_ordered, field="qty_ordered")
                ordered_total += qty
                db.add(
                    JobWorkDeliverable(
                        tenant_id=tenant.id,
                        contract_id=contract.id,
                        style_ref=(dline.style_ref or "").strip() or None,
                        color=(dline.color or "").strip() or None,
                        size=(dline.size or "").strip() or None,
                        style_id=dline.style_id,
                        colorway_id=dline.colorway_id,
                        order_id=dline.order_id,
                        qty_ordered=s4(qty),
                        notes=(dline.notes or "").strip() or None,
                    )
                )
            contract.qty_ordered_total = s4(ordered_total)

        if body.materials is not None:
            existing_m = (
                await db.execute(
                    select(JobWorkMaterial).where(
                        JobWorkMaterial.tenant_id == tenant.id,
                        JobWorkMaterial.contract_id == contract.id,
                    )
                )
            ).scalars().all()
            for row in existing_m:
                await db.delete(row)
            for m in body.materials:
                db.add(
                    JobWorkMaterial(
                        tenant_id=tenant.id,
                        contract_id=contract.id,
                        item_id=m.item_id,
                        style_id=m.style_id,
                        colorway_id=m.colorway_id,
                        consumption_per_unit=s4(q4(m.consumption_per_unit, field="consumption_per_unit")),
                        qty_planned=s4(q4(m.qty_planned, field="qty_planned")),
                        notes=(m.notes or "").strip() or None,
                    )
                )

        contract.updated_by_user_id = user.id
        contract.updated_at = datetime.utcnow()
        try:
            await db.flush()
        except IntegrityError as exc:
            await safe_async_session_rollback(db)
            raise HTTPException(
                status_code=409,
                detail="Cannot replace materials referenced by a bond transfer",
            ) from exc
        await record_doc_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            doc_type="JOB_WORK_CONTRACT",
            doc_id=contract.id,
            event="UPDATED",
            summary=f"Updated job work {contract.contract_no}",
            from_status=contract.status,
            to_status=contract.status,
        )
        await db.commit()
        return await get_detail(db, tenant, contract.id)
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise


async def update_accounting(
    db: AsyncSession,
    tenant: Tenant,
    user: User,
    contract_id: int,
    body: AccountingUpdate,
    role: Role | None = None,
):
    from app.modules.job_work.access import ensure_not_closed, get_contract_for_tenant

    try:
        assert_bill(role)
        contract = await get_contract_for_tenant(db, tenant_id=tenant.id, contract_id=contract_id, for_update=True)
        ensure_not_closed(contract)
        await assert_no_active_bills(db, tenant_id=tenant.id, contract_id=contract.id)

        fields = body.model_fields_set
        next_cc = body.cost_center_id if "cost_center_id" in fields else contract.cost_center_id
        next_ar = body.ar_account_id if "ar_account_id" in fields else contract.ar_account_id
        next_rev = body.revenue_account_id if "revenue_account_id" in fields else contract.revenue_account_id
        await validate_accounting_tags(
            db,
            tenant,
            cost_center_id=next_cc,
            ar_account_id=next_ar,
            revenue_account_id=next_rev,
            customer_id=contract.customer_id,
        )
        if "cost_center_id" in fields:
            contract.cost_center_id = body.cost_center_id
        if "ar_account_id" in fields:
            contract.ar_account_id = body.ar_account_id
        if "revenue_account_id" in fields:
            contract.revenue_account_id = body.revenue_account_id
        contract.updated_by_user_id = user.id
        contract.updated_at = datetime.utcnow()
        await record_doc_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            doc_type="JOB_WORK_CONTRACT",
            doc_id=contract.id,
            event="ACCOUNTING_UPDATED",
            summary=f"Updated accounting tags on {contract.contract_no}",
            from_status=contract.status,
            to_status=contract.status,
        )
        await db.commit()
        return await get_detail(db, tenant, contract.id)
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise


async def contract_print_payload(db: AsyncSession, tenant: Tenant, contract_id: int) -> dict:
    detail = await get_detail(db, tenant, contract_id)
    customer = await db.get(Customer, detail.customer_id)
    if customer and customer.tenant_id != tenant.id:
        customer = None
    final_buyer = None
    if detail.final_customer_id is not None:
        fb = await db.get(Customer, detail.final_customer_id)
        if fb and fb.tenant_id == tenant.id:
            final_buyer = {"id": fb.id, "name": fb.name, "code": fb.customer_code}
    estimated_net = money2(q4(detail.qty_ordered_total) * money2(detail.cm_rate))
    vat_pct = money2(detail.vat_rate_pct or "0")
    estimated_vat = money2(estimated_net * vat_pct / money2("100")) if vat_pct > ZERO else ZERO
    estimated_gross = money2(estimated_net + estimated_vat)
    return {
        "document_type": "JOB_WORK_CONTRACT_AGREEMENT",
        "our_company": {
            "name": tenant.name,
            "address": getattr(tenant, "address", None),
            "phone": getattr(tenant, "phone", None),
            "logo": getattr(tenant, "logo_url", None) or getattr(tenant, "logo", None),
            "company_code": tenant.company_code,
        },
        "principal_company": {
            "id": customer.id if customer else detail.customer_id,
            "name": customer.name if customer else detail.customer_name,
            "legal_entity_name": getattr(customer, "legal_entity_name", None) if customer else None,
            "address": getattr(customer, "address", None) if customer else None,
            "phone": getattr(customer, "phone", None) if customer else None,
            "code": customer.customer_code if customer else None,
        },
        "final_buyer": final_buyer or (
            {"name": detail.final_customer_name} if detail.final_customer_name else None
        ),
        "contract": detail.model_dump(),
        "estimated_cm": {
            "qty_ordered_total": detail.qty_ordered_total,
            "cm_rate": detail.cm_rate,
            "currency": detail.currency,
            "net_amount": s2(estimated_net),
            "vat_amount": s2(estimated_vat),
            "gross_amount": s2(estimated_gross),
            "label": "Estimated CM on ordered qty (not a bill)",
        },
        "note": "Inbound Job Work (CMT) Contract Agreement — customer free-issue materials, CM billing only",
    }


async def confirm_contract(db: AsyncSession, tenant: Tenant, user: User, contract_id: int):
    from sqlalchemy import select

    from app.common.tenant_feature_keys import is_material_inbound_v2_enabled
    from app.models.job_work import JobWorkDeliverable
    from app.modules.job_work.access import ensure_not_closed, get_contract_for_tenant

    contract = await get_contract_for_tenant(db, tenant_id=tenant.id, contract_id=contract_id, for_update=True)
    ensure_not_closed(contract)
    if (contract.status or "").upper() != "DRAFT":
        raise HTTPException(status_code=409, detail="Only DRAFT contracts can be confirmed")
    if not (contract.do_cutting or contract.do_sewing or contract.do_finishing):
        raise HTTPException(status_code=400, detail="Select at least one process before confirm")
    # Phase 2A: when material_inbound_v2 is on, require final customer + real Style on deliverables.
    if is_material_inbound_v2_enabled(tenant.feature_flags):
        if not contract.final_customer_id and not (contract.final_customer_name or "").strip():
            raise HTTPException(
                status_code=400,
                detail="Final customer (buyer) is required before confirming when Material Inbound v2 is on",
            )
        dels = list(
            (
                await db.execute(
                    select(JobWorkDeliverable).where(
                        JobWorkDeliverable.tenant_id == tenant.id,
                        JobWorkDeliverable.contract_id == contract.id,
                    )
                )
            ).scalars().all()
        )
        if not dels:
            raise HTTPException(status_code=400, detail="Add at least one style deliverable before confirm")
        if any(d.style_id is None for d in dels):
            raise HTTPException(
                status_code=400,
                detail="Every deliverable needs a real Style before confirm when Material Inbound v2 is on",
            )
    prev = contract.status
    contract.status = "CONFIRMED"
    contract.updated_by_user_id = user.id
    contract.updated_at = datetime.utcnow()
    await record_doc_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        doc_type="JOB_WORK_CONTRACT",
        doc_id=contract.id,
        event="CONFIRMED",
        summary=f"Confirmed job work {contract.contract_no}",
        from_status=prev,
        to_status="CONFIRMED",
    )
    await db.commit()
    return await get_detail(db, tenant, contract.id)


async def mark_in_progress(db: AsyncSession, contract: JobWorkContract) -> None:
    if (contract.status or "").upper() in {"CONFIRMED"}:
        contract.status = "IN_PROGRESS"
        contract.updated_at = datetime.utcnow()
