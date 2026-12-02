"""Trade Case API: integrated export/import case workflow."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination import MAX_PAGE_SIZE
from app.common.business_date import today_local
from app.common.auth import get_current_user
from app.common.ownership import ensure_owned
from app.common.storage import FileStorageService
from app.common.tenant import require_tenant
from app.config import get_settings
from app.database import get_db
from app.models import (
    AlertInstance,
    BtbLc,
    CurrencyExchangeRate,
    Customer,
    MasterContract,
    Order,
    OrderFollowupAction,
    ProformaInvoice,
    PurchaseOrder,
    Shipment,
    Tenant,
    TradeCase,
    TradeCaseStage,
    TradeCaseStageLog,
    TradeDocument,
    User,
    Vendor,
)
from app.modules.trade_case.permissions import (
    TRADE_PERMISSION_CREATE,
    TRADE_PERMISSION_DOCUMENT_UPLOAD,
    TRADE_PERMISSION_TRANSITION,
    require_trade_permission,
)
from app.modules.audit.service import log_action
from app.modules.trade_case.schemas import (
    TradeCaseCreate,
    TradeCaseDashboardResponse,
    TradeCaseMarginResponse,
    TradeCaseResponse,
    TradeCaseStageCreate,
    TradeCaseStageLogResponse,
    TradeCaseStageResponse,
    TradeCaseTransition,
    TradeCaseUpdate,
)

router = APIRouter(prefix="/trade-cases", tags=["trade-cases"])

_LINKED_ENTITY_MODELS = {
    "trade_case": TradeCase,
    "order": Order,
    "shipment": Shipment,
    "btb_lc": BtbLc,
    "master_contract": MasterContract,
    "proforma_invoice": ProformaInvoice,
    "purchase_order": PurchaseOrder,
    "customer": Customer,
    "vendor": Vendor,
}


DEFAULT_STAGE_FLOW = [
    ("DRAFT", "Draft", 10, [], ["COMMERCIAL"]),
    ("COMMERCIAL", "Commercial Ready", 20, ["PI"], ["LC_OPEN", "BOOKING"]),
    ("LC_OPEN", "LC Open", 30, ["LC"], ["BOOKING"]),
    ("BOOKING", "Shipment Booking", 40, ["BOOKING_CONFIRM"], ["DOCS"]),
    ("DOCS", "Documents Complete", 50, ["BL", "INVOICE", "PACKING_LIST"], ["SHIPPED"]),
    ("SHIPPED", "Shipped", 60, [], ["SETTLED"]),
    ("SETTLED", "Settled", 70, [], []),
]


def _trade_case_to_response(row: TradeCase) -> TradeCaseResponse:
    return TradeCaseResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        direction=row.direction,
        reference=row.reference,
        status=row.status,
        current_stage=row.current_stage,
        order_id=row.order_id,
        customer_id=row.customer_id,
        vendor_id=row.vendor_id,
        proforma_invoice_id=row.proforma_invoice_id,
        master_contract_id=row.master_contract_id,
        btb_lc_id=row.btb_lc_id,
        etd=row.etd.isoformat() if row.etd else None,
        eta=row.eta.isoformat() if row.eta else None,
        amount=float(row.amount) if row.amount is not None else None,
        currency=row.currency,
        cost_amount=float(row.cost_amount) if row.cost_amount is not None else None,
        margin_amount=float(row.margin_amount) if row.margin_amount is not None else None,
        margin_pct=float(row.margin_pct) if row.margin_pct is not None else None,
        base_currency=row.base_currency,
        base_currency_margin=float(row.base_currency_margin) if row.base_currency_margin is not None else None,
        closed_at=row.closed_at.isoformat() if row.closed_at else None,
        created_at=row.created_at.isoformat(),
        updated_at=row.updated_at.isoformat(),
    )


async def _ensure_tenant_user(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")


async def _ensure_default_stages(db: AsyncSession, tenant_id: int) -> None:
    existing = await db.execute(
        select(func.count()).select_from(TradeCaseStage).where(TradeCaseStage.tenant_id == tenant_id)
    )
    if (existing.scalar() or 0) > 0:
        return
    for key, name, sort_order, required_docs, next_keys in DEFAULT_STAGE_FLOW:
        db.add(
            TradeCaseStage(
                tenant_id=tenant_id,
                stage_key=key,
                name=name,
                sort_order=sort_order,
                required_doc_types=required_docs,
                next_stage_keys=next_keys,
                is_active=True,
            )
        )
    await db.flush()


async def _default_customer_from_order(
    db: AsyncSession,
    tenant_id: int,
    *,
    order_id: int | None,
    customer_id: int | None,
) -> int | None:
    """Keep client-supplied customer_id (tenant-checked); otherwise copy from the linked order."""
    if customer_id is not None:
        await ensure_owned(db, Customer, int(customer_id), tenant_id, "Customer")
        return int(customer_id)
    if order_id is None:
        return None
    order = await ensure_owned(db, Order, int(order_id), tenant_id, "Order")
    if order is None or order.customer_id is None:
        return None
    return int(order.customer_id)


async def _validate_trade_case_links(db: AsyncSession, tenant_id: int, payload: dict) -> None:
    order_id = payload.get("order_id")
    if order_id is not None:
        await ensure_owned(db, Order, int(order_id), tenant_id, "Order")
    customer_id = payload.get("customer_id")
    if customer_id is not None:
        await ensure_owned(db, Customer, int(customer_id), tenant_id, "Customer")
    vendor_id = payload.get("vendor_id")
    if vendor_id is not None:
        row = await db.get(Vendor, int(vendor_id))
        if not row or row.tenant_id != tenant_id:
            raise HTTPException(status_code=400, detail="Vendor not found")
    proforma_invoice_id = payload.get("proforma_invoice_id")
    if proforma_invoice_id is not None:
        row = await db.get(ProformaInvoice, int(proforma_invoice_id))
        if not row or row.tenant_id != tenant_id:
            raise HTTPException(status_code=400, detail="Proforma invoice not found")
    master_contract_id = payload.get("master_contract_id")
    if master_contract_id is not None:
        row = await db.get(MasterContract, int(master_contract_id))
        if not row or row.tenant_id != tenant_id:
            raise HTTPException(status_code=400, detail="Master contract not found")
    btb_lc_id = payload.get("btb_lc_id")
    if btb_lc_id is not None:
        row = await db.get(BtbLc, int(btb_lc_id))
        if not row or row.tenant_id != tenant_id:
            raise HTTPException(status_code=400, detail="BTB LC not found")


@router.get("", response_model=list[TradeCaseResponse])
async def list_trade_cases(
    status_filter: str | None = Query(default=None, alias="status"),
    current_stage: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    search: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    at_risk: bool = Query(default=False),
    at_risk_days: int = Query(default=7, ge=1, le=90),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_tenant_user(user, tenant)
    stmt = select(TradeCase).where(TradeCase.tenant_id == tenant.id)
    if status_filter:
        stmt = stmt.where(TradeCase.status == status_filter.strip().upper())
    if current_stage:
        stmt = stmt.where(TradeCase.current_stage == current_stage.strip().upper())
    if direction:
        stmt = stmt.where(TradeCase.direction == direction.strip().upper())
    if date_from is not None:
        stmt = stmt.where(TradeCase.created_at >= datetime.combine(date_from, datetime.min.time()))
    if date_to is not None:
        stmt = stmt.where(TradeCase.created_at <= datetime.combine(date_to, datetime.max.time()))
    if at_risk:
        today = today_local()
        horizon = today + timedelta(days=at_risk_days)
        terminal_stages = ("SETTLED", "SHIPPED")
        stmt = stmt.where(
            TradeCase.etd.isnot(None),
            TradeCase.etd <= horizon,
            TradeCase.closed_at.is_(None),
            TradeCase.current_stage.notin_(terminal_stages),
        )
    if search:
        pattern = f"%{search.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(TradeCase.reference).like(pattern),
                func.lower(TradeCase.status).like(pattern),
                func.lower(TradeCase.current_stage).like(pattern),
            )
        )
    result = await db.execute(
        stmt.order_by(TradeCase.created_at.desc()).limit(limit).offset(offset)
    )
    return [_trade_case_to_response(row) for row in result.scalars().all()]


@router.get("/document-counts")
async def trade_document_and_shipment_counts(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Per trade_case_id: document count and shipment count (for Document Flow and dashboards)."""
    await _ensure_tenant_user(user, tenant)
    doc_rows = await db.execute(
        select(TradeDocument.trade_case_id, func.count())
        .where(TradeDocument.tenant_id == tenant.id)
        .group_by(TradeDocument.trade_case_id)
    )
    ship_rows = await db.execute(
        select(Shipment.trade_case_id, func.count())
        .where(Shipment.tenant_id == tenant.id)
        .group_by(Shipment.trade_case_id)
    )
    documents = {int(r[0]): int(r[1]) for r in doc_rows.all() if r[0] is not None}
    shipments = {int(r[0]): int(r[1]) for r in ship_rows.all() if r[0] is not None}
    return {"documents": documents, "shipments": shipments}


@router.post("", response_model=TradeCaseResponse, status_code=status.HTTP_201_CREATED)
async def create_trade_case(
    body: TradeCaseCreate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(require_trade_permission(TRADE_PERMISSION_CREATE)),
):
    await _ensure_tenant_user(user, tenant)
    await _ensure_default_stages(db, tenant.id)
    payload = body.model_dump()
    payload.pop("notes", None)
    payload["direction"] = str(payload.get("direction") or "EXPORT").strip().upper()
    payload["status"] = str(payload.get("status") or "DRAFT").strip().upper()
    payload["current_stage"] = str(payload.get("current_stage") or "DRAFT").strip().upper()
    payload["customer_id"] = await _default_customer_from_order(
        db,
        tenant.id,
        order_id=payload.get("order_id"),
        customer_id=payload.get("customer_id"),
    )
    await _validate_trade_case_links(db, tenant.id, payload)
    row = TradeCase(tenant_id=tenant.id, **payload)
    db.add(row)
    await db.flush()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="TRADE_CASE_CREATE",
        resource="trade.case",
        details=f"Created trade case {row.reference}",
    )
    await db.refresh(row)
    return _trade_case_to_response(row)


@router.get("/{trade_case_id}", response_model=TradeCaseResponse)
async def get_trade_case(
    trade_case_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_tenant_user(user, tenant)
    row = await db.get(TradeCase, trade_case_id)
    if not row or row.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Trade case not found")
    return _trade_case_to_response(row)


@router.patch("/{trade_case_id}", response_model=TradeCaseResponse)
async def update_trade_case(
    trade_case_id: int,
    body: TradeCaseUpdate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_tenant_user(user, tenant)
    row = await db.get(TradeCase, trade_case_id)
    if not row or row.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Trade case not found")
    updates = body.model_dump(exclude_unset=True)
    if "direction" in updates and updates["direction"] is not None:
        updates["direction"] = str(updates["direction"]).strip().upper()
    if "status" in updates and updates["status"] is not None:
        updates["status"] = str(updates["status"]).strip().upper()
    if "current_stage" in updates and updates["current_stage"] is not None:
        updates["current_stage"] = str(updates["current_stage"]).strip().upper()
    for key in ("status", "current_stage"):
        if key in updates and updates[key] != getattr(row, key):
            raise HTTPException(status_code=400, detail=f"Use the transition endpoint to change {key}")
        updates.pop(key, None)
    effective_order_id = updates["order_id"] if "order_id" in updates else row.order_id
    if "customer_id" in updates:
        effective_customer_id = updates.get("customer_id")
    else:
        effective_customer_id = row.customer_id
    if effective_customer_id is None and effective_order_id is not None:
        updates["customer_id"] = await _default_customer_from_order(
            db,
            tenant.id,
            order_id=effective_order_id,
            customer_id=None,
        )
    elif "customer_id" in updates and updates.get("customer_id") is not None:
        await ensure_owned(db, Customer, int(updates["customer_id"]), tenant.id, "Customer")
    await _validate_trade_case_links(db, tenant.id, updates)
    for key, value in updates.items():
        setattr(row, key, value)
    await db.flush()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="TRADE_CASE_UPDATE",
        resource="trade.case",
        details=f"Updated trade case {row.reference}",
    )
    await db.refresh(row)
    return _trade_case_to_response(row)


@router.get("/{trade_case_id}/stages", response_model=list[TradeCaseStageResponse])
async def list_trade_case_stages(
    trade_case_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_tenant_user(user, tenant)
    row = await db.get(TradeCase, trade_case_id)
    if not row or row.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Trade case not found")
    await _ensure_default_stages(db, tenant.id)
    result = await db.execute(
        select(TradeCaseStage)
        .where(TradeCaseStage.tenant_id == tenant.id, TradeCaseStage.is_active == True)
        .order_by(TradeCaseStage.sort_order.asc(), TradeCaseStage.id.asc())
    )
    return result.scalars().all()


@router.post("/stages", response_model=TradeCaseStageResponse, status_code=status.HTTP_201_CREATED)
async def create_trade_case_stage(
    body: TradeCaseStageCreate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_tenant_user(user, tenant)
    row = TradeCaseStage(tenant_id=tenant.id, **body.model_dump())
    db.add(row)
    await db.flush()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="TRADE_STAGE_CREATE",
        resource="trade.stage",
        details=f"Created stage {row.stage_key}",
    )
    await db.refresh(row)
    return row


@router.get("/{trade_case_id}/stage-log", response_model=list[TradeCaseStageLogResponse])
async def list_trade_case_stage_log(
    trade_case_id: int,
    limit: int = Query(default=500, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_tenant_user(user, tenant)
    result = await db.execute(
        select(TradeCaseStageLog)
        .where(
            TradeCaseStageLog.tenant_id == tenant.id,
            TradeCaseStageLog.trade_case_id == trade_case_id,
        )
        .order_by(TradeCaseStageLog.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    return result.scalars().all()


@router.post("/{trade_case_id}/transition", response_model=TradeCaseResponse)
async def transition_trade_case(
    trade_case_id: int,
    body: TradeCaseTransition,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(require_trade_permission(TRADE_PERMISSION_TRANSITION)),
):
    await _ensure_tenant_user(user, tenant)
    row = await db.get(TradeCase, trade_case_id)
    if not row or row.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Trade case not found")

    await _ensure_default_stages(db, tenant.id)
    target_stage = body.to_stage.strip().upper()
    stage_result = await db.execute(
        select(TradeCaseStage).where(
            TradeCaseStage.tenant_id == tenant.id,
            TradeCaseStage.stage_key == target_stage,
            TradeCaseStage.is_active == True,
        )
    )
    stage = stage_result.scalar_one_or_none()
    if not stage:
        raise HTTPException(status_code=400, detail="Target stage not configured")

    current_stage = row.current_stage or "DRAFT"
    if current_stage != target_stage:
        current_result = await db.execute(
            select(TradeCaseStage).where(
                TradeCaseStage.tenant_id == tenant.id,
                TradeCaseStage.stage_key == current_stage,
            )
        )
        current_stage_row = current_result.scalar_one_or_none()
        allowed = set(current_stage_row.next_stage_keys or []) if current_stage_row else set()
        if allowed and target_stage not in allowed:
            raise HTTPException(status_code=400, detail=f"Invalid stage transition: {current_stage} -> {target_stage}")

    required_doc_types = [str(x).upper() for x in (stage.required_doc_types or [])]
    if required_doc_types:
        docs_result = await db.execute(
            select(TradeDocument.document_type).where(
                TradeDocument.tenant_id == tenant.id,
                TradeDocument.trade_case_id == row.id,
            )
        )
        doc_types = {str(x).upper() for x in docs_result.scalars().all()}
        missing = [t for t in required_doc_types if t not in doc_types]
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Missing required documents for {target_stage}: {', '.join(missing)}",
            )

    previous_stage = row.current_stage
    row.current_stage = target_stage
    row.status = target_stage
    if target_stage == "SETTLED":
        row.closed_at = datetime.utcnow()
    db.add(
        TradeCaseStageLog(
            tenant_id=tenant.id,
            trade_case_id=row.id,
            from_stage=previous_stage,
            to_stage=target_stage,
            user_id=user.id,
            notes=body.notes,
        )
    )
    await db.flush()
    # Phase E: when moving to SHIPPED or DOCS, create a follow-up for "Confirm settlement" if order linked
    if target_stage in ("SHIPPED", "DOCS") and row.order_id is not None:
        existing = await db.execute(
            select(OrderFollowupAction).where(
                OrderFollowupAction.tenant_id == tenant.id,
                OrderFollowupAction.order_id == row.order_id,
                OrderFollowupAction.external_id == row.id,
            )
        )
        if existing.scalar_one_or_none() is None:
            db.add(
                OrderFollowupAction(
                    tenant_id=tenant.id,
                    order_id=row.order_id,
                    phase="TRADE",
                    title="Confirm settlement / Close trade case",
                    description=f"Trade case {row.reference} reached {target_stage}. Confirm settlement and close case.",
                    is_template_generated=False,
                    is_mandatory=False,
                    is_active=True,
                    status="pending",
                    external_id=row.id,
                )
            )
            await db.flush()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="TRADE_CASE_TRANSITION",
        resource="trade.case",
        details=f"Transitioned trade case {row.reference}: {previous_stage} -> {target_stage}",
    )
    await db.refresh(row)
    return _trade_case_to_response(row)


@router.post("/{trade_case_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_trade_document(
    trade_case_id: int,
    document_type: str = Form(...),
    shipment_id: int | None = Form(default=None),
    linked_entity_type: str | None = Form(default=None),
    linked_entity_id: int | None = Form(default=None),
    file: UploadFile = File(...),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(require_trade_permission(TRADE_PERMISSION_DOCUMENT_UPLOAD)),
):
    await _ensure_tenant_user(user, tenant)
    trade_case = await db.get(TradeCase, trade_case_id)
    if not trade_case or trade_case.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Trade case not found")
    await ensure_owned(db, Shipment, shipment_id, tenant.id, "Shipment")
    linked_model = _LINKED_ENTITY_MODELS.get((linked_entity_type or "").strip().lower())
    if linked_model is not None:
        await ensure_owned(db, linked_model, linked_entity_id, tenant.id, "Linked record")

    content_type = file.content_type or ""
    safe_name, _api_url, full_path_str = await FileStorageService.save_file(file, tenant.id, "trade_docs")

    version_result = await db.execute(
        select(func.count()).select_from(TradeDocument).where(
            TradeDocument.tenant_id == tenant.id,
            TradeDocument.trade_case_id == trade_case_id,
            TradeDocument.document_type == document_type.strip().upper(),
        )
    )
    version = int(version_result.scalar() or 0) + 1

    row = TradeDocument(
        tenant_id=tenant.id,
        trade_case_id=trade_case_id,
        shipment_id=shipment_id,
        document_type=document_type.strip().upper(),
        file_name=file.filename or safe_name,
        storage_path=full_path_str,
        version=version,
        linked_entity_type=linked_entity_type,
        linked_entity_id=linked_entity_id,
        uploaded_by_id=user.id,
    )
    db.add(row)
    await db.flush()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="TRADE_DOCUMENT_UPLOAD",
        resource="trade.document",
        details=f"Uploaded {row.document_type} for trade case {trade_case.reference}",
    )

    out: dict = {
        "id": row.id,
        "trade_case_id": row.trade_case_id,
        "document_type": row.document_type,
        "file_name": row.file_name,
        "version": row.version,
        "created_at": row.created_at.isoformat(),
        "extract_suggestions": None,
    }
    # Wave 2: optional confirm-first field suggestions (never auto-transitions stages).
    from app.common.tenant_feature_keys import is_trade_document_extract_v1_enabled

    if is_trade_document_extract_v1_enabled(tenant.feature_flags):
        try:
            from pathlib import Path

            from app.modules.ai_extract.service import extract_shipping_doc_form

            raw = Path(full_path_str).read_bytes()
            # Soft cap so a huge PDF cannot stall upload response.
            if len(raw) <= 8 * 1024 * 1024:
                extracted = await extract_shipping_doc_form(
                    db, tenant.id, raw, content_type or "application/octet-stream"
                )
                # Response-only; nothing is written onto shipment / trade case automatically.
                if hasattr(extracted, "model_dump"):
                    out["extract_suggestions"] = extracted.model_dump()
                elif isinstance(extracted, dict):
                    out["extract_suggestions"] = extracted
        except Exception:
            # Fail closed to a normal upload; suggestions are optional.
            out["extract_suggestions"] = None
    return out


@router.get("/{trade_case_id}/documents")
async def list_trade_documents(
    trade_case_id: int,
    limit: int = Query(default=500, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_tenant_user(user, tenant)
    result = await db.execute(
        select(TradeDocument)
        .where(
            TradeDocument.tenant_id == tenant.id,
            TradeDocument.trade_case_id == trade_case_id,
        )
        .order_by(TradeDocument.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = result.scalars().all()
    api_prefix = get_settings().api_v1_prefix.rstrip("/")
    out: list[dict] = []
    for row in rows:
        file_url = f"{api_prefix}/files/trade_docs/{Path(row.storage_path).name}"
        out.append(
            {
                "id": row.id,
                "trade_case_id": row.trade_case_id,
                "shipment_id": row.shipment_id,
                "document_type": row.document_type,
                "file_name": row.file_name,
                "file_url": file_url,
                "version": row.version,
                "linked_entity_type": row.linked_entity_type,
                "linked_entity_id": row.linked_entity_id,
                "uploaded_by_id": row.uploaded_by_id,
                "created_at": row.created_at.isoformat(),
            }
        )
    return out


@router.delete("/{trade_case_id}/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_trade_document(
    trade_case_id: int,
    document_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(require_trade_permission(TRADE_PERMISSION_DOCUMENT_UPLOAD)),
):
    """Delete a trade document. Allowed only when the trade case status is DRAFT."""
    await _ensure_tenant_user(user, tenant)
    trade_case = await db.get(TradeCase, trade_case_id)
    if not trade_case or trade_case.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Trade case not found")
    if (trade_case.status or "").upper() != "DRAFT":
        raise HTTPException(
            status_code=400,
            detail="Documents can only be deleted when the trade case is in DRAFT status",
        )
    doc = await db.get(TradeDocument, document_id)
    if (
        not doc
        or doc.tenant_id != tenant.id
        or doc.trade_case_id != trade_case_id
    ):
        raise HTTPException(status_code=404, detail="Document not found")
    doc_type = doc.document_type
    FileStorageService.delete_trade_document_file(tenant.id, doc.storage_path)
    await db.delete(doc)
    await db.flush()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="TRADE_DOCUMENT_DELETE",
        resource="trade.document",
        details=f"Deleted document {doc_type} (id={document_id}) for trade case {trade_case.reference}",
    )
    return None


@router.get("/{trade_case_id}/documents/{document_id}/download")
async def download_trade_document(
    trade_case_id: int,
    document_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_tenant_user(user, tenant)
    row = await db.get(TradeDocument, document_id)
    if (
        not row
        or row.tenant_id != tenant.id
        or row.trade_case_id != trade_case_id
    ):
        raise HTTPException(status_code=404, detail="Document not found")
    full_path = FileStorageService.resolve_trade_document_path(tenant.id, row.storage_path)
    if full_path is None:
        raise HTTPException(status_code=404, detail="File not found on disk")
    return FileResponse(
        path=str(full_path),
        filename=row.file_name,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/{trade_case_id}/margin", response_model=TradeCaseMarginResponse)
async def get_trade_case_margin(
    trade_case_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_tenant_user(user, tenant)
    trade_case = await db.get(TradeCase, trade_case_id)
    if not trade_case or trade_case.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Trade case not found")

    base_ccy = (trade_case.base_currency or tenant.base_currency or "BDT").strip().upper()
    amount = Decimal(str(trade_case.amount)) if trade_case.amount is not None else None
    amount_ccy = (trade_case.currency or "").strip().upper() or None
    if amount is None and trade_case.proforma_invoice_id:
        pi = await db.get(ProformaInvoice, trade_case.proforma_invoice_id)
        if pi and pi.tenant_id == tenant.id and pi.amount is not None:
            amount = Decimal(str(pi.amount))
            amount_ccy = (pi.currency or "").strip().upper() or amount_ccy
    amount_ccy = amount_ccy or base_ccy

    # Purchase-order cost below is in base currency, so revenue is converted to base currency first.
    fx_rate = await _rate_to_base(db, tenant, amount_ccy, base_ccy)
    amount_base = (amount * fx_rate).quantize(Decimal("0.01")) if amount is not None and fx_rate else None

    # Purchase-order cost: `base_total_amount` is already in base currency. We also count POs whose
    # base value is missing, or that are in another currency without a stored rate (their base value
    # was saved at rate 1), so the screen can warn that the cost may be off.
    estimated_cost: float | None = None
    cost_po_count: int | None = None
    cost_po_missing_base_count: int | None = None
    cost_po_unrated_count: int | None = None
    po_filters = None
    if trade_case.btb_lc_id:
        po_filters = [PurchaseOrder.tenant_id == tenant.id, PurchaseOrder.btb_lc_id == trade_case.btb_lc_id]
    elif trade_case.vendor_id is not None:
        po_filters = [
            PurchaseOrder.tenant_id == tenant.id,
            PurchaseOrder.vendor_id == trade_case.vendor_id,
            or_(PurchaseOrder.status == "APPROVED", PurchaseOrder.status == "RECEIVED"),
        ]
    if po_filters is not None:
        po_ccy = func.upper(func.trim(func.coalesce(PurchaseOrder.currency, "")))
        unrated = and_(po_ccy != "", po_ccy != base_ccy, PurchaseOrder.exchange_rate_to_base.is_(None))
        po_row = (
            await db.execute(
                select(
                    func.coalesce(func.sum(PurchaseOrder.base_total_amount), 0),
                    func.count(PurchaseOrder.id),
                    func.count(PurchaseOrder.id).filter(PurchaseOrder.base_total_amount.is_(None)),
                    func.count(PurchaseOrder.id).filter(unrated),
                ).where(*po_filters)
            )
        ).one()
        estimated_cost = float(po_row[0] or 0)
        cost_po_count = int(po_row[1] or 0)
        cost_po_missing_base_count = int(po_row[2] or 0)
        cost_po_unrated_count = int(po_row[3] or 0)

    margin_amount = None
    margin_pct = None
    notes: list[str] = []
    if amount is not None and fx_rate is None:
        notes.append(
            f"No exchange rate from {amount_ccy} to {base_ccy}; add one under currency settings to see the margin."
        )
    if cost_po_missing_base_count:
        notes.append(f"{cost_po_missing_base_count} purchase order(s) have no {base_ccy} value and are not in the cost.")
    if cost_po_unrated_count:
        notes.append(
            f"{cost_po_unrated_count} purchase order(s) in a foreign currency have no exchange rate; "
            f"their cost may not be in {base_ccy}."
        )
    margin_note = " ".join(notes) or None
    if amount_base is not None and estimated_cost is not None:
        cost = Decimal(str(estimated_cost))
        margin_dec = amount_base - cost
        margin_amount = float(margin_dec)
        if amount_base > 0:
            margin_pct = float((margin_dec / amount_base * 100).quantize(Decimal("0.0001")))

    return TradeCaseMarginResponse(
        trade_case_id=trade_case.id,
        amount=float(amount) if amount is not None else None,
        estimated_cost=estimated_cost,
        margin_amount=margin_amount,
        margin_pct=margin_pct,
        currency=trade_case.currency,
        base_currency=trade_case.base_currency,
        base_currency_margin=float(trade_case.base_currency_margin) if trade_case.base_currency_margin is not None else None,
        amount_base=float(amount_base) if amount_base is not None else None,
        fx_rate_to_base=float(fx_rate) if fx_rate is not None else None,
        margin_currency=base_ccy,
        margin_note=margin_note,
        amount_currency=amount_ccy if amount is not None else None,
        estimated_cost_currency=base_ccy if estimated_cost is not None else None,
        cost_po_count=cost_po_count,
        cost_po_missing_base_count=cost_po_missing_base_count,
        cost_po_unrated_count=cost_po_unrated_count,
    )


async def _rate_to_base(db: AsyncSession, tenant: Tenant, from_ccy: str, base_ccy: str) -> Decimal | None:
    """Latest active tenant rate from_ccy -> base_ccy effective on or before today (1 for the same currency)."""
    if from_ccy == base_ccy:
        return Decimal("1")
    rate = (
        await db.execute(
            select(CurrencyExchangeRate.exchange_rate)
            .where(
                CurrencyExchangeRate.tenant_id == tenant.id,
                CurrencyExchangeRate.from_currency == from_ccy,
                CurrencyExchangeRate.to_currency == base_ccy,
                CurrencyExchangeRate.is_active.is_(True),
                CurrencyExchangeRate.effective_date <= today_local(tenant),
            )
            .order_by(CurrencyExchangeRate.effective_date.desc(), CurrencyExchangeRate.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if rate is None or Decimal(str(rate)) <= 0:
        return None
    return Decimal(str(rate))


@router.get("/dashboard/summary", response_model=TradeCaseDashboardResponse)
async def get_trade_dashboard_summary(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_tenant_user(user, tenant)
    total_result = await db.execute(
        select(func.count()).select_from(TradeCase).where(TradeCase.tenant_id == tenant.id)
    )
    total_cases = int(total_result.scalar() or 0)

    open_result = await db.execute(
        select(func.count()).select_from(TradeCase).where(
            TradeCase.tenant_id == tenant.id,
            TradeCase.current_stage.notin_(("SETTLED",)),
        )
    )
    shipped_result = await db.execute(
        select(func.count()).select_from(TradeCase).where(
            TradeCase.tenant_id == tenant.id,
            TradeCase.current_stage == "SHIPPED",
        )
    )
    settled_result = await db.execute(
        select(func.count()).select_from(TradeCase).where(
            TradeCase.tenant_id == tenant.id,
            TradeCase.current_stage == "SETTLED",
        )
    )

    missing_docs_result = await db.execute(
        select(func.count()).select_from(TradeCase).where(
            TradeCase.tenant_id == tenant.id,
            TradeCase.current_stage.in_(("COMMERCIAL", "LC_OPEN", "BOOKING", "DOCS")),
            ~TradeCase.id.in_(
                select(TradeDocument.trade_case_id).where(TradeDocument.tenant_id == tenant.id)
            ),
        )
    )

    overdue_shipments_result = await db.execute(
        select(func.count()).select_from(AlertInstance).where(
            AlertInstance.tenant_id == tenant.id,
            AlertInstance.alert_type == "trade_shipment_delayed",
            AlertInstance.status.in_(("new", "acknowledged", "in_progress", "snoozed", "escalated")),
        )
    )
    risk_result = await db.execute(
        select(TradeCase.id)
        .where(TradeCase.tenant_id == tenant.id)
        .order_by(TradeCase.updated_at.asc())
        .limit(10)
    )
    return TradeCaseDashboardResponse(
        total_cases=total_cases,
        open_cases=int(open_result.scalar() or 0),
        shipped_cases=int(shipped_result.scalar() or 0),
        settled_cases=int(settled_result.scalar() or 0),
        missing_docs_cases=int(missing_docs_result.scalar() or 0),
        overdue_shipments=int(overdue_shipments_result.scalar() or 0),
        at_risk_case_ids=[int(r[0]) for r in risk_result.all()],
    )
