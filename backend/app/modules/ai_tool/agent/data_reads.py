"""Thin tenant-scoped read helpers for AI agent commercial / inventory / HR tools.

These wrap model queries (commercial and inventory logic lives mainly in routers).
Every lookup filters ``tenant_id``; another tenant's id looks like not found.
Money and salary fields are omitted unless the caller already passed the matching gate.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant, User
from app.models.commercial import BtbLc, ExportCase, MasterContract, ProformaInvoice
from app.models.hr import Employee
from app.models.inventory import DeliveryChallan, EnhancedGatePass, GoodsReceiving, WarehouseTransfer

COMMERCIAL_KINDS = ("proforma_invoice", "master_contract", "btb_lc", "export_case")
INVENTORY_DOC_KINDS = ("goods_receiving", "delivery_challan", "gate_pass", "warehouse_transfer")

_MAX_HITS = 8


def _q(s: str) -> str:
    return (s or "").strip()[:120]


async def search_commercial(
    db: AsyncSession,
    *,
    tenant_id: int,
    query: str,
    kind: str | None = None,
) -> dict[str, Any]:
    q = _q(query)
    if len(q) < 2:
        return {"summary": "Give at least 2 characters to search for.", "data": {"items": []}, "citations": []}
    like = f"%{q}%"
    kinds = {kind} if kind in COMMERCIAL_KINDS else set(COMMERCIAL_KINDS)
    items: list[dict[str, Any]] = []
    citations: list[dict[str, str]] = []

    if "proforma_invoice" in kinds:
        rows = (
            await db.execute(
                select(ProformaInvoice)
                .where(
                    ProformaInvoice.tenant_id == tenant_id,
                    or_(ProformaInvoice.reference.ilike(like), ProformaInvoice.status.ilike(like)),
                )
                .order_by(ProformaInvoice.id.desc())
                .limit(_MAX_HITS)
            )
        ).scalars().all()
        for r in rows:
            href = f"/app/commercial/proforma-invoices/{r.id}/edit"
            item = {
                "kind": "proforma_invoice",
                "id": r.id,
                "reference": r.reference,
                "status": r.status,
                "href": href,
            }
            items.append(item)
            citations.append({"label": f"PI {r.reference}", "href": href, "record_type": "proforma_invoice"})

    if "master_contract" in kinds:
        rows = (
            await db.execute(
                select(MasterContract)
                .where(
                    MasterContract.tenant_id == tenant_id,
                    or_(
                        MasterContract.reference.ilike(like),
                        MasterContract.lc_number.ilike(like),
                        MasterContract.status.ilike(like),
                        MasterContract.buyer_name.ilike(like),
                    ),
                )
                .order_by(MasterContract.id.desc())
                .limit(_MAX_HITS)
            )
        ).scalars().all()
        for r in rows:
            href = f"/app/commercial/master-contracts?highlight={r.id}"
            ref = r.reference or r.lc_number or str(r.id)
            item = {
                "kind": "master_contract",
                "id": r.id,
                "reference": r.reference,
                "lc_number": r.lc_number,
                "status": r.status,
                "href": href,
            }
            items.append(item)
            citations.append({"label": f"MSC/LC {ref}", "href": href, "record_type": "master_contract"})

    if "btb_lc" in kinds:
        rows = (
            await db.execute(
                select(BtbLc)
                .where(
                    BtbLc.tenant_id == tenant_id,
                    or_(BtbLc.reference.ilike(like), BtbLc.status.ilike(like)),
                )
                .order_by(BtbLc.id.desc())
                .limit(_MAX_HITS)
            )
        ).scalars().all()
        for r in rows:
            href = "/app/commercial/btb-lcs"
            item = {
                "kind": "btb_lc",
                "id": r.id,
                "reference": r.reference,
                "status": r.status,
                "master_contract_id": r.master_contract_id,
                "href": href,
            }
            items.append(item)
            citations.append({"label": f"BTB {r.reference}", "href": href, "record_type": "btb_lc"})

    if "export_case" in kinds:
        rows = (
            await db.execute(
                select(ExportCase)
                .where(
                    ExportCase.tenant_id == tenant_id,
                    or_(ExportCase.reference.ilike(like), ExportCase.status.ilike(like)),
                )
                .order_by(ExportCase.id.desc())
                .limit(_MAX_HITS)
            )
        ).scalars().all()
        for r in rows:
            href = f"/app/commercial/export-cases/{r.id}/edit"
            item = {
                "kind": "export_case",
                "id": r.id,
                "reference": r.reference,
                "status": r.status,
                "href": href,
            }
            items.append(item)
            citations.append({"label": f"Export case {r.reference}", "href": href, "record_type": "export_case"})

    items = items[:_MAX_HITS]
    citations = citations[:_MAX_HITS]
    return {
        "summary": f"Found {len(items)} commercial record(s).",
        "data": {"items": items},
        "citations": citations,
    }


async def get_commercial_summary(
    db: AsyncSession,
    *,
    tenant_id: int,
    kind: str,
    record_id: int,
) -> dict[str, Any]:
    not_found = {"summary": "Record not found.", "data": {"kind": kind, "id": record_id}}
    if kind not in COMMERCIAL_KINDS or record_id < 1:
        return not_found

    if kind == "proforma_invoice":
        row = (
            await db.execute(
                select(ProformaInvoice).where(ProformaInvoice.id == record_id, ProformaInvoice.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if row is None:
            return not_found
        href = f"/app/commercial/proforma-invoices/{row.id}/edit"
        facts = {
            "reference": row.reference,
            "status": row.status,
            "direction": getattr(row, "direction", None),
            "master_contract_id": getattr(row, "master_contract_id", None),
        }
        return {
            "summary": f"PI {row.reference} is {row.status}.",
            "data": {"kind": kind, "id": row.id, "href": href, "facts": facts},
            "citations": [{"label": f"PI {row.reference}", "href": href, "record_type": kind}],
        }

    if kind == "master_contract":
        row = (
            await db.execute(
                select(MasterContract).where(MasterContract.id == record_id, MasterContract.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if row is None:
            return not_found
        href = f"/app/commercial/master-contracts?highlight={row.id}"
        ref = row.reference or getattr(row, "lc_number", None) or str(row.id)
        facts = {
            "reference": row.reference,
            "lc_number": getattr(row, "lc_number", None),
            "status": row.status,
            "contract_type": getattr(row, "contract_type", None),
        }
        return {
            "summary": f"Master contract {ref} is {row.status}.",
            "data": {"kind": kind, "id": row.id, "href": href, "facts": facts},
            "citations": [{"label": f"MSC/LC {ref}", "href": href, "record_type": kind}],
        }

    if kind == "btb_lc":
        row = (
            await db.execute(select(BtbLc).where(BtbLc.id == record_id, BtbLc.tenant_id == tenant_id))
        ).scalar_one_or_none()
        if row is None:
            return not_found
        href = "/app/commercial/btb-lcs"
        facts = {
            "reference": row.reference,
            "status": row.status,
            "master_contract_id": row.master_contract_id,
        }
        return {
            "summary": f"BTB LC {row.reference} is {row.status}.",
            "data": {"kind": kind, "id": row.id, "href": href, "facts": facts},
            "citations": [{"label": f"BTB {row.reference}", "href": href, "record_type": kind}],
        }

    row = (
        await db.execute(select(ExportCase).where(ExportCase.id == record_id, ExportCase.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if row is None:
        return not_found
    href = f"/app/commercial/export-cases/{row.id}/edit"
    facts = {"reference": row.reference, "status": row.status}
    return {
        "summary": f"Export case {row.reference} is {row.status}.",
        "data": {"kind": kind, "id": row.id, "href": href, "facts": facts},
        "citations": [{"label": f"Export case {row.reference}", "href": href, "record_type": kind}],
    }


async def search_inventory_docs(
    db: AsyncSession,
    *,
    tenant_id: int,
    query: str,
    kind: str | None = None,
) -> dict[str, Any]:
    q = _q(query)
    if len(q) < 2:
        return {"summary": "Give at least 2 characters to search for.", "data": {"items": []}, "citations": []}
    like = f"%{q}%"
    kinds = {kind} if kind in INVENTORY_DOC_KINDS else set(INVENTORY_DOC_KINDS)
    items: list[dict[str, Any]] = []
    citations: list[dict[str, str]] = []

    if "goods_receiving" in kinds:
        rows = (
            await db.execute(
                select(GoodsReceiving)
                .where(GoodsReceiving.tenant_id == tenant_id, GoodsReceiving.grn_code.ilike(like))
                .order_by(GoodsReceiving.id.desc())
                .limit(_MAX_HITS)
            )
        ).scalars().all()
        for r in rows:
            href = f"/app/inventory/goods-receiving/{r.id}/print"
            items.append({"kind": "goods_receiving", "id": r.id, "code": r.grn_code, "status": r.status, "href": href})
            citations.append({"label": f"GRN {r.grn_code}", "href": href, "record_type": "goods_receiving"})

    if "delivery_challan" in kinds:
        rows = (
            await db.execute(
                select(DeliveryChallan)
                .where(DeliveryChallan.tenant_id == tenant_id, DeliveryChallan.challan_code.ilike(like))
                .order_by(DeliveryChallan.id.desc())
                .limit(_MAX_HITS)
            )
        ).scalars().all()
        for r in rows:
            href = f"/app/inventory/delivery-challans/{r.id}"
            items.append(
                {"kind": "delivery_challan", "id": r.id, "code": r.challan_code, "status": r.status, "href": href}
            )
            citations.append({"label": f"Challan {r.challan_code}", "href": href, "record_type": "delivery_challan"})

    if "gate_pass" in kinds:
        rows = (
            await db.execute(
                select(EnhancedGatePass)
                .where(EnhancedGatePass.tenant_id == tenant_id, EnhancedGatePass.gate_pass_code.ilike(like))
                .order_by(EnhancedGatePass.id.desc())
                .limit(_MAX_HITS)
            )
        ).scalars().all()
        for r in rows:
            href = f"/app/inventory/enhanced-gate-passes/{r.id}"
            items.append({"kind": "gate_pass", "id": r.id, "code": r.gate_pass_code, "status": r.status, "href": href})
            citations.append({"label": f"Gate pass {r.gate_pass_code}", "href": href, "record_type": "gate_pass"})

    if "warehouse_transfer" in kinds:
        rows = (
            await db.execute(
                select(WarehouseTransfer)
                .where(WarehouseTransfer.tenant_id == tenant_id, WarehouseTransfer.transfer_code.ilike(like))
                .order_by(WarehouseTransfer.id.desc())
                .limit(_MAX_HITS)
            )
        ).scalars().all()
        for r in rows:
            href = "/app/inventory/warehouse-transfers"
            items.append(
                {"kind": "warehouse_transfer", "id": r.id, "code": r.transfer_code, "status": r.status, "href": href}
            )
            citations.append(
                {"label": f"Transfer {r.transfer_code}", "href": href, "record_type": "warehouse_transfer"}
            )

    items = items[:_MAX_HITS]
    citations = citations[:_MAX_HITS]
    return {
        "summary": f"Found {len(items)} inventory document(s).",
        "data": {"items": items},
        "citations": citations,
    }


async def get_inventory_doc_summary(
    db: AsyncSession,
    *,
    tenant_id: int,
    kind: str,
    record_id: int,
) -> dict[str, Any]:
    not_found = {"summary": "Record not found.", "data": {"kind": kind, "id": record_id}}
    if kind not in INVENTORY_DOC_KINDS or record_id < 1:
        return not_found

    if kind == "goods_receiving":
        row = (
            await db.execute(
                select(GoodsReceiving).where(GoodsReceiving.id == record_id, GoodsReceiving.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if row is None:
            return not_found
        href = f"/app/inventory/goods-receiving/{row.id}/print"
        return {
            "summary": f"GRN {row.grn_code} is {row.status}.",
            "data": {
                "kind": kind,
                "id": row.id,
                "href": href,
                "facts": {"code": row.grn_code, "status": row.status},
            },
            "citations": [{"label": f"GRN {row.grn_code}", "href": href, "record_type": kind}],
        }

    if kind == "delivery_challan":
        row = (
            await db.execute(
                select(DeliveryChallan).where(DeliveryChallan.id == record_id, DeliveryChallan.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if row is None:
            return not_found
        href = f"/app/inventory/delivery-challans/{row.id}"
        return {
            "summary": f"Challan {row.challan_code} is {row.status}.",
            "data": {
                "kind": kind,
                "id": row.id,
                "href": href,
                "facts": {"code": row.challan_code, "status": row.status},
            },
            "citations": [{"label": f"Challan {row.challan_code}", "href": href, "record_type": kind}],
        }

    if kind == "gate_pass":
        row = (
            await db.execute(
                select(EnhancedGatePass).where(
                    EnhancedGatePass.id == record_id, EnhancedGatePass.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return not_found
        href = f"/app/inventory/enhanced-gate-passes/{row.id}"
        return {
            "summary": f"Gate pass {row.gate_pass_code} is {row.status}.",
            "data": {
                "kind": kind,
                "id": row.id,
                "href": href,
                "facts": {"code": row.gate_pass_code, "status": row.status},
            },
            "citations": [{"label": f"Gate pass {row.gate_pass_code}", "href": href, "record_type": kind}],
        }

    row = (
        await db.execute(
            select(WarehouseTransfer).where(
                WarehouseTransfer.id == record_id, WarehouseTransfer.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return not_found
    href = "/app/inventory/warehouse-transfers"
    return {
        "summary": f"Transfer {row.transfer_code} is {row.status}.",
        "data": {
            "kind": kind,
            "id": row.id,
            "href": href,
            "facts": {"code": row.transfer_code, "status": row.status},
        },
        "citations": [{"label": f"Transfer {row.transfer_code}", "href": href, "record_type": kind}],
    }


async def get_employee_ops_summary(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    employee_id: int,
) -> dict[str, Any]:
    """Leave / attendance style overview only — salary omitted unless the overview service allows it."""
    not_found = {"summary": "Record not found.", "data": {"employee_id": employee_id}}
    if employee_id < 1:
        return not_found
    employee = (
        await db.execute(select(Employee).where(Employee.id == employee_id, Employee.tenant_id == tenant.id))
    ).scalar_one_or_none()
    if employee is None:
        return not_found

    from app.modules.hr.employee_overview_service import employee_overview

    overview = await employee_overview(db, tenant=tenant, user=user, employee=employee)
    # Keep chat payload small and avoid leaking blocked salary blocks as numbers.
    name = " ".join(
        p for p in (getattr(employee, "first_name", None) or "", getattr(employee, "last_name", None) or "") if p
    ).strip()
    safe: dict[str, Any] = {
        "employee_id": employee.id,
        "employee_code": employee.employee_code,
        "full_name": name or None,
        "is_active": getattr(employee, "is_active", None),
    }
    for key in ("leave", "attendance", "employment", "checklist"):
        block = overview.get(key)
        if isinstance(block, dict) and block.get("allowed") is False:
            safe[key] = {"allowed": False}
        elif isinstance(block, dict):
            # Drop nested money if present
            trimmed = {k: v for k, v in block.items() if k not in {"salary", "bank", "gross", "basic"}}
            safe[key] = trimmed
    salary = overview.get("salary")
    if isinstance(salary, dict) and salary.get("allowed") is True:
        safe["salary"] = {"allowed": True, "note": "Salary details are available on the employee profile."}
    else:
        safe["salary"] = {"allowed": False}

    href = f"/app/hr/employees/{employee.id}/profile"
    label = safe.get("employee_code") or safe.get("full_name") or str(employee.id)
    return {
        "summary": f"Employee {label}: leave and attendance summary loaded.",
        "data": safe,
        "citations": [{"label": f"Employee {label}", "href": href, "record_type": "employee"}],
    }
