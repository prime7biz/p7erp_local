"""Enterprise AI Phase 6: monthly AI token usage export (read-only).

Groups ``ai_usage_log`` for one tenant and calendar month by feature, split into billable and non-billable
using ``usage_class`` (failed / aborted runs carry the ``non_billable:`` prefix and zero cost). Cost is Decimal
and returned as a 6-decimal string. This is a usage statement, not a posted invoice: nothing is written.
"""

from __future__ import annotations

import csv
import io
from calendar import monthrange
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai_tool.usage_class import BILLABLE, NON_BILLABLE, NON_BILLABLE_PREFIX, classify_ai_usage

MAX_FEATURES = 500


def month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    if not (2000 <= year <= 2100 and 1 <= month <= 12):
        raise ValueError("invalid year or month")
    last = monthrange(year, month)[1]
    return datetime(year, month, 1), datetime(year, month, last, 23, 59, 59, 999999)


def _q6(v: Any) -> str:
    return str(Decimal(str(v or 0)).quantize(Decimal("0.000001")))


def build_invoice(year: int, month: int, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Pure: ``rows`` = ``[{feature, calls, prompt_tokens, completion_tokens, total_tokens, cost}]``."""
    lines: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        feature = str(r.get("feature") or "unknown")
        usage_class = classify_ai_usage(feature, failed=False)
        base = feature[len(NON_BILLABLE_PREFIX):] if feature.startswith(NON_BILLABLE_PREFIX) else feature
        line = lines.setdefault(
            (base, usage_class),
            {"feature": base, "usage_class": usage_class, "calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
             "total_tokens": 0, "cost_usd": Decimal("0")},
        )
        line["calls"] += int(r.get("calls") or 0)
        line["prompt_tokens"] += int(r.get("prompt_tokens") or 0)
        line["completion_tokens"] += int(r.get("completion_tokens") or 0)
        line["total_tokens"] += int(r.get("total_tokens") or 0)
        line["cost_usd"] += Decimal(str(r.get("cost") or 0))

    out_lines = [
        {**v, "cost_usd": _q6(v["cost_usd"])}
        for _, v in sorted(lines.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    ]
    totals: dict[str, dict[str, Any]] = {}
    for cls in (BILLABLE, NON_BILLABLE):
        subset = [v for v in lines.values() if v["usage_class"] == cls]
        totals[cls] = {
            "calls": sum(v["calls"] for v in subset),
            "total_tokens": sum(v["total_tokens"] for v in subset),
            "cost_usd": _q6(sum((v["cost_usd"] for v in subset), Decimal("0"))),
        }
    return {
        "period": f"{year:04d}-{month:02d}",
        "lines": out_lines,
        "totals": totals,
        # Non-billable runs must carry zero cost; anything else is flagged for review.
        "reconciled": Decimal(totals[NON_BILLABLE]["cost_usd"]) == 0,
        "note": "Usage statement only; no invoice or voucher is created.",
    }


async def load_usage_rows(db: AsyncSession, tenant_id: int, year: int, month: int) -> list[dict[str, Any]]:
    from app.models import AiUsageLog

    start, end = month_bounds(year, month)
    result = await db.execute(
        select(
            AiUsageLog.feature,
            func.count(AiUsageLog.id),
            func.coalesce(func.sum(AiUsageLog.prompt_tokens), 0),
            func.coalesce(func.sum(AiUsageLog.completion_tokens), 0),
            func.coalesce(func.sum(AiUsageLog.total_tokens), 0),
            func.coalesce(func.sum(AiUsageLog.estimated_cost_usd), 0),
        )
        .where(AiUsageLog.tenant_id == tenant_id, AiUsageLog.created_at >= start, AiUsageLog.created_at <= end)
        .group_by(AiUsageLog.feature)
        .order_by(AiUsageLog.feature)
        .limit(MAX_FEATURES)
    )
    return [
        {"feature": f, "calls": c, "prompt_tokens": p, "completion_tokens": ct, "total_tokens": t, "cost": cost}
        for f, c, p, ct, t, cost in result.all()
    ]


async def export_invoice(db: AsyncSession, tenant_id: int, year: int, month: int) -> dict[str, Any]:
    return build_invoice(year, month, await load_usage_rows(db, tenant_id, year, month))


def invoice_to_csv(invoice: dict[str, Any]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["period", "feature", "usage_class", "calls", "prompt_tokens", "completion_tokens", "total_tokens", "cost_usd"])
    for ln in invoice["lines"]:
        w.writerow([invoice["period"], _csv_safe(ln["feature"]), ln["usage_class"], ln["calls"], ln["prompt_tokens"],
                    ln["completion_tokens"], ln["total_tokens"], ln["cost_usd"]])
    return buf.getvalue()


def _csv_safe(text: str) -> str:
    """Avoid spreadsheet formula injection from free-text feature labels."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


async def ops_summary(db: AsyncSession, tenant_id: int, year: int, month: int) -> dict[str, Any]:
    inv = await export_invoice(db, tenant_id, year, month)
    return {
        "period": inv["period"],
        "billable": inv["totals"][BILLABLE],
        "non_billable": inv["totals"][NON_BILLABLE],
        "features": len(inv["lines"]),
        "reconciled": inv["reconciled"],
    }
