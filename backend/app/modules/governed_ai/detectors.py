"""Exception agents: deterministic detectors that *propose* actions.

Each finding has a stable ``key`` and a suggested action (notify someone). Nothing is sent
until a person confirms it through the router; see ``router.confirm_exception``.

Agents:
- ``tna_delay``     — overdue TNA / follow-up actions (reuses the merch alert rule).
- ``lc_expiry``     — LC / master contract expiring within 14 days (reuses the trade alert rule).
- ``bom_shortfall`` — orders due within 45 days whose BOM materials are not fully on purchase orders.
- ``finance_exceptions`` — Finance Control Tower cards (budget breach, negative cash, stock vs GL, old unbilled
  GRNs); acknowledge only, never a notification.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

AGENTS: dict[str, str] = {
    "tna_delay": "TNA delay",
    "lc_expiry": "LC expiry",
    "bom_shortfall": "BOM shortfall",
    "finance_exceptions": "Finance exceptions",
    "mfg_bottleneck": "Production bottlenecks",
    # Wave 2 detectors (confirm-first; never auto-notify)
    "material_watchlist": "Material watchlist",
    "qc_reject_unclaimed": "QC reject unclaimed",
    "commercial_drift": "Commercial drift",
}
# Manufacturing Intelligence Phase 4 agent: shows stored predictive findings (flag mfg_predictive_intelligence_v1).
MFG_AGENTS = frozenset({"mfg_bottleneck"})
# Agents that read finance data: extra gates (flags finance_ai_insights_v2 + finance_control_tower_v2, fail-closed
# ai.tools.finance.read, soft finance.mis_report.view), acknowledge-only actions, never part of the owner brief.
FINANCE_AGENTS = frozenset({"finance_exceptions"})
FINANCE_GRN_UNBILLED_DAYS = 30
# Control Tower cards the finance agent turns into findings (code -> severity of the finding).
FINANCE_AGENT_CARDS = {
    "BUDGET_BREACH": "high",
    "NEGATIVE_CASH": "high",
    "STOCK_GL_MISMATCH": "high",
    "GRN_NOT_BILLED": "medium",
}
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
BOM_HORIZON_DAYS = 45
BOM_TOLERANCE = Decimal("0.98")
CLOSED_ORDER_STATUSES = ("COMPLETED", "CANCELLED", "CLOSED", "SHIPPED", "DELIVERED")
MAX_PER_AGENT = 50


def _finding(
    *,
    agent: str,
    key: str,
    severity: str,
    title: str,
    detail: str,
    recommended_action: str,
    href: str | None,
    order_id: int | None = None,
    assignee_user_id: int | None = None,
) -> dict[str, Any]:
    return {
        "agent": agent,
        "agent_label": AGENTS[agent],
        "key": key,
        "severity": severity,
        "title": title,
        "detail": detail,
        "recommended_action": recommended_action,
        "href": href,
        "order_id": order_id,
        "assignee_user_id": assignee_user_id,
    }


async def detect_tna_delay(db: AsyncSession, tenant_id: int) -> list[dict[str, Any]]:
    from app.models.merch import Order, OrderFollowupAction
    from app.modules.merch.alert_rules import rule_tna_action_overdue

    hits = await rule_tna_action_overdue(db, tenant_id, None)
    if not hits:
        return []
    action_ids = [h["entity_id"] for h in hits]
    rows = (
        await db.execute(
            select(OrderFollowupAction.id, OrderFollowupAction.assigned_to_id, Order.order_code)
            .join(Order, Order.id == OrderFollowupAction.order_id)
            .where(OrderFollowupAction.tenant_id == tenant_id, OrderFollowupAction.id.in_(action_ids))
        )
    ).all()
    meta = {r.id: (r.assigned_to_id, r.order_code) for r in rows}
    out = []
    for h in hits:
        assignee, code = meta.get(h["entity_id"], (None, None))
        out.append(
            _finding(
                agent="tna_delay",
                key=h["natural_key"],
                severity=h["severity"],
                title=f"{code or 'Order'} · {h['title']}",
                detail=h["description"],
                recommended_action=h["recommended_action"],
                href=f"/app/orders/{h['order_id']}" if h.get("order_id") else None,
                order_id=h.get("order_id"),
                assignee_user_id=assignee,
            )
        )
    return out


async def detect_lc_expiry(db: AsyncSession, tenant_id: int) -> list[dict[str, Any]]:
    from app.modules.merch.alert_rules import rule_trade_lc_expiry_soon

    hits = await rule_trade_lc_expiry_soon(db, tenant_id, None)
    out = []
    for h in hits:
        facts = (h.get("evidence_json") or {}).get("facts") or {}
        days = facts.get("days_until_expiry")
        expiry = facts.get("expiry_date")
        if isinstance(days, int) and days < 0:
            title = h["title"].replace("expiry soon", "expired")
            detail = f"Linked LC/contract expired {-days} day(s) ago ({expiry})."
        else:
            title, detail = h["title"], h["description"]
        out.append(
            _finding(
                agent="lc_expiry",
                key=h["natural_key"],
                severity=h["severity"],
                title=title,
                detail=detail,
                recommended_action=h["recommended_action"],
                href=f"/app/trade/cases/{h['entity_id']}",
                order_id=h.get("order_id"),
            )
        )
    return out


def _required_per_unit(line: Any) -> Decimal:
    gross = getattr(line, "bom_gross_consumption_per_unit", None)
    if gross:
        return Decimal(str(gross))
    base = Decimal(str(line.base_consumption or 0))
    wastage = Decimal(str(line.wastage_pct or 0))
    return base * (Decimal("1") + wastage / Decimal("100"))


async def detect_bom_shortfall(db: AsyncSession, tenant_id: int, *, today: date | None = None) -> list[dict[str, Any]]:
    from app.models.costing import Item
    from app.models.inventory import PurchaseOrder, PurchaseOrderItem
    from app.models.merch import Bom, BomItem, Order

    today = today or date.today()
    horizon = today + timedelta(days=BOM_HORIZON_DAYS)
    orders = (
        await db.execute(
            select(Order)
            .where(
                Order.tenant_id == tenant_id,
                Order.delivery_date.is_not(None),
                Order.delivery_date >= today,
                Order.delivery_date <= horizon,
                func.upper(Order.status).notin_(CLOSED_ORDER_STATUSES),
                Order.quantity.is_not(None),
                Order.quantity > 0,
            )
            .order_by(Order.delivery_date)
            .limit(200)
        )
    ).scalars().all()
    if not orders:
        return []
    order_ids = [o.id for o in orders]
    boms = (
        await db.execute(
            select(Bom)
            .where(Bom.tenant_id == tenant_id, Bom.order_id.in_(order_ids), Bom.is_active.is_(True))
            .order_by(Bom.order_id, Bom.version_no.desc())
        )
    ).scalars().all()
    latest_bom: dict[int, Any] = {}
    for b in boms:
        latest_bom.setdefault(b.order_id, b)
    if not latest_bom:
        return []
    lines = (
        await db.execute(
            select(BomItem).where(
                BomItem.tenant_id == tenant_id,
                BomItem.bom_id.in_([b.id for b in latest_bom.values()]),
                BomItem.item_id.is_not(None),
            )
        )
    ).scalars().all()
    by_bom: dict[int, list[Any]] = {}
    for ln in lines:
        by_bom.setdefault(ln.bom_id, []).append(ln)
    po_rows = (
        await db.execute(
            select(
                func.coalesce(PurchaseOrderItem.source_order_id, PurchaseOrder.source_order_id).label("oid"),
                PurchaseOrderItem.item_id,
                func.sum(PurchaseOrderItem.quantity),
            )
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
            .where(
                PurchaseOrderItem.tenant_id == tenant_id,
                func.upper(PurchaseOrder.status).notin_(("CANCELLED", "CANCELED", "REJECTED")),
                func.coalesce(PurchaseOrderItem.source_order_id, PurchaseOrder.source_order_id).in_(order_ids),
            )
            .group_by("oid", PurchaseOrderItem.item_id)
        )
    ).all()
    ordered = {(int(r[0]), int(r[1])): Decimal(str(r[2] or 0)) for r in po_rows}
    item_ids = {ln.item_id for ln in lines}
    names = (
        {i.id: i.name for i in (await db.execute(select(Item).where(Item.id.in_(item_ids)))).scalars().all()}
        if item_ids
        else {}
    )
    out: list[dict[str, Any]] = []
    for o in orders:
        bom = latest_bom.get(o.id)
        if not bom:
            continue
        required: dict[int, Decimal] = {}
        for ln in by_bom.get(bom.id, []):
            required[ln.item_id] = required.get(ln.item_id, Decimal("0")) + _required_per_unit(ln) * Decimal(o.quantity)
        short = []
        for item_id, need in required.items():
            have = ordered.get((o.id, item_id), Decimal("0"))
            if need > 0 and have < need * BOM_TOLERANCE:
                short.append((item_id, need, have))
        if not short:
            continue
        short.sort(key=lambda x: (x[1] - x[2]) / x[1], reverse=True)
        days_left = (o.delivery_date - today).days
        severity = "critical" if days_left <= 14 else "high" if days_left <= 30 else "medium"
        top = ", ".join(
            f"{names.get(i, f'item {i}')} {float(h):,.0f}/{float(n):,.0f}" for i, n, h in short[:3]
        )
        out.append(
            _finding(
                agent="bom_shortfall",
                key=f"bom_shortfall:order:{o.id}:bom:{bom.id}",
                severity=severity,
                title=f"{o.order_code} · {len(short)} material(s) not fully on PO",
                detail=f"Delivery in {days_left} day(s). Ordered vs required: {top}.",
                recommended_action="Raise or increase purchase orders for the missing materials.",
                href=f"/app/orders/{o.id}",
                order_id=o.id,
            )
        )
    return out


async def detect_finance_exceptions(
    db: AsyncSession, tenant_id: int, *, today: date | None = None
) -> list[dict[str, Any]]:
    """Read-only: budget lines at or over 100%, negative cash, stock-vs-GL mismatch, GRNs not billed for
    FINANCE_GRN_UNBILLED_DAYS+ days. Numbers come from the Control Tower service (same figures as that page).
    The only actions are navigation (href) and acknowledge; nothing is posted or changed."""
    from datetime import timedelta

    from app.common.business_date import today_local
    from app.common.tenant_feature_keys import is_finance_ai_insights_v2_enabled, is_finance_control_tower_v2_enabled
    from app.models import Tenant
    from app.modules.finance.control.control_tower_service import build_control_tower

    tenant = await db.get(Tenant, tenant_id)
    if tenant is None or tenant.id != tenant_id:
        return []
    flags = tenant.feature_flags
    if not is_finance_ai_insights_v2_enabled(flags) or not is_finance_control_tower_v2_enabled(flags):
        return []
    as_of = today or today_local(tenant)
    tower = await build_control_tower(db, tenant, as_of=as_of, severity="all")
    out: list[dict[str, Any]] = []
    for card in tower.cards:
        severity = FINANCE_AGENT_CARDS.get(card.code)
        if severity is None or card.count <= 0 or (card.note and "could not be calculated" in card.note):
            continue
        if card.code == "GRN_NOT_BILLED":
            # Raised once the oldest unbilled GRN is FINANCE_GRN_UNBILLED_DAYS old; count and amount cover every
            # unbilled GRN, exactly as on the Control Tower card.
            if card.oldest_date is None or card.oldest_date > as_of - timedelta(days=FINANCE_GRN_UNBILLED_DAYS):
                continue
        amount = f" totalling {tower.base_currency} {card.amount:,.2f}" if card.amount else ""
        oldest = (
            f" Oldest: {card.oldest_date.isoformat()} ({(as_of - card.oldest_date).days} days)."
            if card.oldest_date
            else ""
        )
        out.append(
            _finding(
                agent="finance_exceptions",
                key=f"finance_exception:{card.code}",
                severity=severity,
                title=f"{card.label}: {card.count}",
                detail=f"{card.count} item(s){amount}.{oldest}",
                recommended_action="Open the Finance Control Tower list, review the items and fix them in the normal screens.",
                href=card.href,
            )
        )
    return out


async def detect_mfg_bottleneck(db: AsyncSession, tenant_id: int) -> list[dict[str, Any]]:
    """OPEN Phase 4 findings (written by the daily job), highest priority first. Same minimal content as the alert
    (plan 15 section 17.3): no vendor, PO, efficiency, lateness or probability values."""
    from app.common.tenant_feature_keys import (
        is_manufacturing_intelligence_v1_enabled,
        is_mfg_predictive_intelligence_v1_enabled,
    )
    from app.models import Order, SewingLine, Tenant
    from app.models.mfg_predictive import FINDING_OPEN, MfgPredictiveFinding
    from app.modules.mfg_planning.predictive_alert_rules import alert_payload, predictions_href

    flags = (await db.execute(select(Tenant.feature_flags).where(Tenant.id == tenant_id))).scalar_one_or_none()
    if not (is_manufacturing_intelligence_v1_enabled(flags) and is_mfg_predictive_intelligence_v1_enabled(flags)):
        return []
    f = MfgPredictiveFinding
    rows = (
        await db.execute(
            select(f, Order.order_code, SewingLine.line_code)
            .outerjoin(Order, (Order.id == f.order_id) & (Order.tenant_id == tenant_id))
            .outerjoin(SewingLine, (SewingLine.id == f.line_id) & (SewingLine.tenant_id == tenant_id))
            .where(f.tenant_id == tenant_id, f.status == FINDING_OPEN, f.decision_status.is_(None))
            .order_by(f.priority.desc(), f.id)
            .limit(MAX_PER_AGENT)
        )
    ).all()
    out: list[dict[str, Any]] = []
    for finding, order_code, line_code in rows:
        a = alert_payload(finding, order_code, line_code)
        out.append(
            _finding(
                agent="mfg_bottleneck",
                key=a["natural_key"],
                severity=finding.severity,
                title=a["title"],
                detail=a["description"],
                recommended_action=a["recommended_action"],
                href=predictions_href(finding.id),
                order_id=finding.order_id,
            )
        )
    return out


async def detect_material_watchlist(db: AsyncSession, tenant_id: int) -> list[dict[str, Any]]:
    """Material Control leak buckets (Wave 2). Needs ``material_budget_plan_v1``; confirm-first only."""
    from app.common.business_date import today_local
    from app.common.tenant_feature_keys import is_material_budget_plan_v1_enabled
    from app.models import Tenant
    from app.modules.material_control.budget_watchlist_service import build_leak_watchlist

    tenant = await db.get(Tenant, tenant_id)
    if tenant is None or not is_material_budget_plan_v1_enabled(tenant.feature_flags):
        return []
    data = await build_leak_watchlist(db, tenant_id=tenant_id, as_of=today_local(tenant))
    buckets = (
        ("aging_remnants", "high", "Aging remnant stock", "Open Material Control → Overview and clear aged FIFO remnants."),
        ("unbilled_grni", "medium", "Unbilled GRNs", "Match vendor bills to received GRNs or raise a debit note."),
        ("overbuy_vs_bom", "medium", "Overbuy vs BOM", "Review open POs against approved BOM need before more buying."),
        ("process_loss_over_std", "medium", "Process loss over standard", "Review IDT loss exceptions on the Material Control hub."),
    )
    out: list[dict[str, Any]] = []
    for key, severity, title, action in buckets:
        bucket = data.get(key) or {}
        count = int(bucket.get("count") or 0)
        if count <= 0:
            continue
        detail_bits = [f"{count} item(s)"]
        if key == "aging_remnants" and bucket.get("fifo_value"):
            detail_bits.append(f"FIFO value {bucket['fifo_value']}")
        out.append(
            _finding(
                agent="material_watchlist",
                key=f"material_watchlist:{key}",
                severity=severity,
                title=title,
                detail="; ".join(detail_bits) + ".",
                recommended_action=action,
                href="/app/inventory/material-control",
            )
        )
    return out[:MAX_PER_AGENT]


async def detect_qc_reject_unclaimed(db: AsyncSession, tenant_id: int) -> list[dict[str, Any]]:
    """QC rejects / holds without cleared debit-note claim (Wave 2)."""
    from app.models.inventory import GrnQualityInspection

    rows = list(
        (
            await db.execute(
                select(GrnQualityInspection)
                .where(
                    GrnQualityInspection.tenant_id == tenant_id,
                    or_(
                        GrnQualityInspection.rejected_qty > 0,
                        GrnQualityInspection.hold_qty > 0,
                    ),
                )
                .order_by(GrnQualityInspection.id.desc())
                .limit(MAX_PER_AGENT)
            )
        ).scalars().all()
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        status_u = str(r.status or "").upper()
        result_u = str(r.result or "").upper()
        suggested = bool(getattr(r, "debit_note_suggested", False))
        completed_claim = status_u in ("COMPLETED", "DONE", "CLOSED") and (
            suggested or result_u in ("FAIL", "PARTIAL", "REJECT")
        )
        pending_risk = status_u == "PENDING"
        if not (completed_claim or pending_risk):
            continue
        grn_id = getattr(r, "goods_receiving_id", None)
        out.append(
            _finding(
                agent="qc_reject_unclaimed",
                key=f"qc_reject_unclaimed:qi:{r.id}",
                severity="high" if completed_claim else "medium",
                title=f"QC reject/hold on GRN inspection #{r.id}",
                detail=(
                    f"Status {r.status}; rejected {r.rejected_qty or 0}, hold {r.hold_qty or 0}"
                    f"{'; debit note suggested' if suggested else ''}."
                ),
                recommended_action="Open the GRN, clear QC disposition, and raise a debit note if the reject stays.",
                href=f"/app/inventory/goods-receiving/{grn_id}" if grn_id else "/app/inventory/goods-receiving",
            )
        )
    return out[:MAX_PER_AGENT]


async def detect_commercial_drift(db: AsyncSession, tenant_id: int) -> list[dict[str, Any]]:
    """Order vs quotation commercial drift (Wave 2). Reuses Control Tower drift scan."""
    from app.modules.merch.commercial_drift_explain_service import scan_commercial_drift_orders

    items = await scan_commercial_drift_orders(db, tenant_id=tenant_id, item_limit=MAX_PER_AGENT)
    out: list[dict[str, Any]] = []
    for it in items:
        codes = ", ".join(it.get("codes") or []) or "drift"
        out.append(
            _finding(
                agent="commercial_drift",
                key=f"commercial_drift:order:{it['order_id']}",
                severity="medium",
                title=f"{it.get('order_code') or 'Order'} vs quotation drift",
                detail=f"Codes: {codes}. Quotation {it.get('quotation_code') or it.get('quotation_id')}.",
                recommended_action="Open Merch Control Tower → commercial drift and align price, qty, or delivery before changing the order.",
                href="/app/merch/control-tower",
                order_id=int(it["order_id"]),
            )
        )
    return out


DETECTORS = {
    "tna_delay": detect_tna_delay,
    "lc_expiry": detect_lc_expiry,
    "bom_shortfall": detect_bom_shortfall,
    "finance_exceptions": detect_finance_exceptions,
    "mfg_bottleneck": detect_mfg_bottleneck,
    "material_watchlist": detect_material_watchlist,
    "qc_reject_unclaimed": detect_qc_reject_unclaimed,
    "commercial_drift": detect_commercial_drift,
}


def sort_findings(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda x: (SEVERITY_ORDER.get(x["severity"], 9), x["agent"], x["title"]))
