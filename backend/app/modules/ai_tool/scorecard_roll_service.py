"""P2-3: nightly supplier + buyer scorecard digest (confirm-first notify, no ERP writes).

Reuses live ``vendor_scorecard`` / ``build_buyer_ar_scorecard``. Stores one
``AiAgentDecision`` per tenant per business day (``scorecard_roll:YYYY-MM-DD``)
so beat + manual overlap stay idempotent without a new table.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import today_local
from app.common.tenant_feature_keys import (
    is_ai_scorecard_nightly_v1_enabled,
    is_buyer_ar_scorecard_v1_enabled,
)
from app.models import Role, Tenant, User
from app.models.ai_agents import AiAgentDecision
from app.modules.notifications.service import notify_user

logger = logging.getLogger(__name__)

ROLL_AGENT = "score_roll"  # AiAgentDecision.agent is String(32)
VENDOR_HREF = "/app/inventory/vendor-scorecard"
BUYER_HREF = "/app/accounts/reports/buyer-ar-scorecard"


def summarize_vendor_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Pure summary from vendor scorecard rows (QC + OTD enrichment)."""
    at_risk = 0
    qc_risk = 0
    qc_alerts = 0
    late_pos = 0
    top: list[dict[str, Any]] = []
    for row in rows:
        band = str(row.get("score_band") or "")
        if band == "AT_RISK":
            at_risk += 1
        elif band == "QC_RISK":
            qc_risk += 1
        if row.get("alert"):
            qc_alerts += 1
        late_pos += int(row.get("otd_late_count") or 0)
        top.append(
            {
                "vendor_id": row.get("vendor_id"),
                "vendor_name": row.get("vendor_name"),
                "score_band": band or None,
                "rejection_rate_pct": row.get("rejection_rate_pct"),
                "otd_rate_pct": row.get("otd_rate_pct"),
            }
        )
    top.sort(
        key=lambda r: (
            0 if r.get("score_band") == "AT_RISK" else 1 if r.get("score_band") == "QC_RISK" else 2,
            -float(r.get("rejection_rate_pct") or 0),
            float(r.get("otd_rate_pct") if r.get("otd_rate_pct") is not None else 999),
        )
    )
    return {
        "vendor_count": len(rows),
        "at_risk_count": at_risk,
        "qc_risk_count": qc_risk,
        "qc_alert_count": qc_alerts,
        "otd_late_po_count": late_pos,
        "top_vendors": top[:5],
    }


def summarize_buyer_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Pure summary from buyer AR scorecard response (or None when flag off)."""
    if not payload:
        return {"enabled": False, "buyer_count": 0, "critical_count": 0, "watch_count": 0, "top_buyers": []}
    rows = list(payload.get("rows") or [])
    critical = 0
    watch = 0
    top: list[dict[str, Any]] = []
    for row in rows:
        band = str(row.get("score_band") or "")
        if band == "CRITICAL":
            critical += 1
        elif band == "WATCH":
            watch += 1
        top.append(
            {
                "customer_id": row.get("customer_id"),
                "customer_name": row.get("customer_name"),
                "score_band": band or None,
                "overdue_pct": row.get("overdue_pct"),
            }
        )
    return {
        "enabled": True,
        "buyer_count": len(rows),
        "critical_count": critical,
        "watch_count": watch,
        "top_buyers": top[:5],
    }


def build_digest_body(*, vendor: dict[str, Any], buyer: dict[str, Any]) -> str:
    parts = [
        f"Suppliers: {vendor.get('vendor_count', 0)} scored; "
        f"{vendor.get('at_risk_count', 0)} at risk, {vendor.get('qc_risk_count', 0)} QC risk, "
        f"{vendor.get('otd_late_po_count', 0)} late PO receipts.",
    ]
    if buyer.get("enabled"):
        parts.append(
            f"Buyers: {buyer.get('buyer_count', 0)} open AR; "
            f"{buyer.get('critical_count', 0)} critical, {buyer.get('watch_count', 0)} watch."
        )
    else:
        parts.append("Buyer AR scorecard flag is off — supplier digest only.")
    parts.append("Open Vendor Scorecard (and Buyer AR if enabled). No posts were made.")
    return " ".join(parts)[:2000]


async def _manager_ids(db: AsyncSession, tenant_id: int) -> list[int]:
    return list(
        (
            await db.execute(
                select(User.id)
                .join(Role, Role.id == User.role_id)
                .where(
                    User.tenant_id == tenant_id,
                    User.is_active.is_(True),
                    func.lower(Role.name).in_(("admin", "manager", "owner")),
                )
                .limit(20)
            )
        ).scalars()
    )


async def roll_tenant(db: AsyncSession, tenant: Tenant) -> dict[str, Any]:
    """Compute scorecards for one tenant and notify managers once per business day."""
    tid = int(tenant.id)
    if not is_ai_scorecard_nightly_v1_enabled(tenant.feature_flags):
        return {"tenant_id": tid, "skipped": True, "reason": "flag_off"}

    from app.modules.inventory.grn_qc_service import vendor_scorecard

    as_of = today_local(tenant)
    digest_key = f"scorecard_roll:{as_of.isoformat()}"

    vendor_rows = await vendor_scorecard(db, tid, days=90)
    vendor_summary = summarize_vendor_rows(vendor_rows)

    buyer_summary: dict[str, Any]
    if is_buyer_ar_scorecard_v1_enabled(tenant.feature_flags):
        from app.modules.finance.buyer_ar_scorecard_service import build_buyer_ar_scorecard

        buyer_payload = await build_buyer_ar_scorecard(db, tenant, as_of=as_of, limit=100)
        buyer_summary = summarize_buyer_payload(buyer_payload)
    else:
        buyer_summary = summarize_buyer_payload(None)

    needs_attention = (
        int(vendor_summary.get("at_risk_count") or 0)
        + int(vendor_summary.get("qc_risk_count") or 0)
        + int(vendor_summary.get("qc_alert_count") or 0)
        + int(buyer_summary.get("critical_count") or 0)
    )

    await db.execute(select(Tenant.id).where(Tenant.id == tid).with_for_update())
    already = (
        await db.execute(
            select(AiAgentDecision.id).where(
                AiAgentDecision.tenant_id == tid,
                AiAgentDecision.exception_key == digest_key,
            )
        )
    ).scalar_one_or_none()

    digest_sent = False
    notified = 0
    # Match governed scan: only write a digest when there is something to review.
    if already is None and needs_attention > 0:
        managers = await _manager_ids(db, tid)
        body = build_digest_body(vendor=vendor_summary, buyer=buyer_summary)
        title = f"Scorecard roll-up: {needs_attention} risk signal(s)"
        href = BUYER_HREF if buyer_summary.get("enabled") and buyer_summary.get("critical_count") else VENDOR_HREF
        for mid in managers:
            notify_user(
                db,
                tenant_id=tid,
                user_id=mid,
                kind="ai_scorecard_roll",
                title=title[:200],
                body=body,
                href=href,
            )
            notified += 1
        db.add(
            AiAgentDecision(
                tenant_id=tid,
                agent=ROLL_AGENT,
                exception_key=digest_key,
                decision="NOTIFIED",
                note=body[:500],
                recipients_count=notified,
                decided_by=None,
                recommendation_json={
                    "as_of": as_of.isoformat(),
                    "vendor": vendor_summary,
                    "buyer": buyer_summary,
                    "needs_attention": needs_attention,
                },
            )
        )
        digest_sent = True

    return {
        "tenant_id": tid,
        "skipped": False,
        "digest_key": digest_key,
        "digest_sent": digest_sent,
        "managers_notified": notified,
        "needs_attention": needs_attention,
        "vendor": vendor_summary,
        "buyer": buyer_summary,
    }
