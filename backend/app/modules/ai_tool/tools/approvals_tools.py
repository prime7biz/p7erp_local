from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authority.challan_gate_class_chain import STATUS_ENTERED, STATUS_RECOMMENDED
from app.models import (
    BankReconciliation,
    DeliveryChallan,
    EnhancedGatePass,
    LeaveRequest,
    PaymentRun,
    PayrollApproval,
    Voucher,
)
from app.models.hr_class_request import HrClassRequest
from app.modules.ai_tool.query_parser import parse_search_query

# Pending HR class requests awaiting recommend / approve (not drafts or terminal).
_HR_CLASS_PENDING = ("SUBMITTED", "RECOMMENDED", "RETURNED")


async def _count(db: AsyncSession, stmt) -> int:
    return int((await db.execute(stmt)).scalar() or 0)


async def pending_approval_counts(
    db: AsyncSession,
    *,
    tenant_id: int,
    include_finance: bool = True,
    include_hr: bool = True,
    include_inventory: bool = False,
) -> dict[str, int]:
    """Pending approval counts per queue. Queues the caller may not see are left out (not zeroed)."""
    counts: dict[str, int] = {}
    if include_finance:
        counts["vouchers"] = await _count(
            db,
            select(func.count()).select_from(Voucher).where(
                Voucher.tenant_id == tenant_id,
                Voucher.status.in_(["SUBMITTED", "CHECKED", "RECOMMENDED"]),
            ),
        )
        counts["payment_runs"] = await _count(
            db,
            select(func.count()).select_from(PaymentRun).where(
                PaymentRun.tenant_id == tenant_id,
                PaymentRun.status == "DRAFT",
            ),
        )
        counts["bank_reconciliations"] = await _count(
            db,
            select(func.count()).select_from(BankReconciliation).where(
                BankReconciliation.tenant_id == tenant_id,
                BankReconciliation.is_finalized.is_(False),
            ),
        )
    if include_hr:
        counts["leave_requests"] = await _count(
            db,
            select(func.count()).select_from(LeaveRequest).where(
                LeaveRequest.tenant_id == tenant_id,
                LeaveRequest.status.in_(["PENDING", "SUBMITTED"]),
            ),
        )
        counts["payroll_approvals"] = await _count(
            db,
            select(func.count()).select_from(PayrollApproval).where(
                PayrollApproval.tenant_id == tenant_id,
                func.upper(PayrollApproval.action) == "PENDING",
            ),
        )
        counts["hr_class_requests"] = await _count(
            db,
            select(func.count()).select_from(HrClassRequest).where(
                HrClassRequest.tenant_id == tenant_id,
                HrClassRequest.status.in_(_HR_CLASS_PENDING),
            ),
        )
    if include_inventory:
        counts["challan_class"] = await _count(
            db,
            select(func.count()).select_from(DeliveryChallan).where(
                DeliveryChallan.tenant_id == tenant_id,
                DeliveryChallan.class_approval_status.in_([STATUS_ENTERED, STATUS_RECOMMENDED]),
            ),
        )
        counts["gate_class"] = await _count(
            db,
            select(func.count()).select_from(EnhancedGatePass).where(
                EnhancedGatePass.tenant_id == tenant_id,
                EnhancedGatePass.class_approval_status.in_([STATUS_ENTERED, STATUS_RECOMMENDED]),
            ),
        )
    return counts


_QUEUE_LABELS = {
    "vouchers": "Vouchers",
    "payment_runs": "Payment Runs",
    "bank_reconciliations": "Bank Reconciliations",
    "leave_requests": "Leave Requests",
    "payroll_approvals": "Payroll Approvals",
    "hr_class_requests": "HR class requests",
    "challan_class": "Delivery challan class chain",
    "gate_class": "Gate pass class chain",
}

_QUEUE_HREFS = {
    "vouchers": "/app/accounts/vouchers/approval-queue",
    "payment_runs": "/app/approvals",
    "bank_reconciliations": "/app/approvals",
    "leave_requests": "/app/hr/leave/approvals",
    "payroll_approvals": "/app/hr/payroll/approvals",
    "hr_class_requests": "/app/hr/requests",
    "challan_class": "/app/approvals",
    "gate_class": "/app/approvals",
}


async def get_pending_approvals(
    db: AsyncSession,
    *,
    tenant_id: int,
    include_finance: bool = True,
    include_hr: bool = True,
    include_inventory: bool = False,
) -> dict:
    counts = await pending_approval_counts(
        db,
        tenant_id=tenant_id,
        include_finance=include_finance,
        include_hr=include_hr,
        include_inventory=include_inventory,
    )
    total = sum(counts.values())
    return {
        "title": "Pending Approvals",
        "summary": f"Total pending approval items: {total}.",
        "data": {"total_pending": total, **counts},
    }


async def search_pending_approvals(
    db: AsyncSession,
    *,
    tenant_id: int,
    prompt: str,
    include_finance: bool = True,
    include_hr: bool = True,
    include_inventory: bool = False,
) -> dict:
    query = parse_search_query(prompt)
    counts = await pending_approval_counts(
        db,
        tenant_id=tenant_id,
        include_finance=include_finance,
        include_hr=include_hr,
        include_inventory=include_inventory,
    )
    total = sum(counts.values())
    threshold = query.min_count
    items = [{"queue": _QUEUE_LABELS[key], "count": value} for key, value in counts.items()]
    items.sort(key=lambda x: x["count"], reverse=True)
    summary = (
        f"Found {total} pending approvals."
        if threshold is None
        else f"Found {total} pending approvals against threshold {threshold}."
    )
    return {
        "title": "Pending Approvals Search",
        "summary": summary,
        "data": {
            "applied_filters": [f"threshold >= {threshold}"] if threshold is not None else [],
            "threshold_met": True if threshold is None else total >= threshold,
            "total_pending": total,
            "items": items,
        },
    }


async def build_approvals_briefing(
    db: AsyncSession,
    *,
    tenant_id: int,
    include_finance: bool = True,
    include_hr: bool = True,
    include_inventory: bool = False,
) -> dict:
    """Deterministic ranked briefing for All Approvals (Wave 1A). Counts only — no auto-approve."""
    counts = await pending_approval_counts(
        db,
        tenant_id=tenant_id,
        include_finance=include_finance,
        include_hr=include_hr,
        include_inventory=include_inventory,
    )
    ranked = sorted(
        (
            {
                "key": key,
                "label": _QUEUE_LABELS.get(key, key),
                "count": value,
                "href": _QUEUE_HREFS.get(key),
            }
            for key, value in counts.items()
            if value > 0
        ),
        key=lambda x: (-x["count"], x["label"]),
    )
    total = sum(counts.values())
    if total == 0:
        summary = "No pending approval queues in the sections you can see."
    else:
        top = ", ".join(f"{r['label']} ({r['count']})" for r in ranked[:3])
        summary = f"{total} pending item(s). Highest queues: {top}."
    return {
        "summary": summary,
        "total_pending": total,
        "ranked": ranked,
        "counts": counts,
        "source": "rules",
    }
