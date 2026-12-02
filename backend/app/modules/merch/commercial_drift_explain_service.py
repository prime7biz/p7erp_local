"""Read-only commercial drift list + explain for Merch Control Tower (Wave 1A).

Reuses ``list_commercial_discrepancies`` (order frozen snapshot vs live quotation).
Deterministic rules text always; optional AI wording uses count-only facts and
``validate_answer`` so the model cannot invent money or stock numbers.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Order, Quotation
from app.modules.orders.commercial_snapshot_service import list_commercial_discrepancies

# Keep in sync with merch_control_tower_service drift scan.
_DRIFT_SCAN_CAP = 250
_EXTRA_DRIFT_CODES = frozenset({"DELIVERY_DATE_DRIFT", "QTY_ORDER_VS_QUOTE_PROJECTION"})
_ITEM_LIMIT = 50


def _is_commercial_drift_code(code: str | None) -> bool:
    c = code or ""
    return c.startswith("DRIFT_") or c in _EXTRA_DRIFT_CODES


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _rules_text(*, order_count: int, discrepancy_count: int, code_counts: Counter[str], items: list[dict]) -> str:
    if order_count == 0:
        return (
            "No commercial drift found in the recent order scan. "
            "Frozen conversion snapshots still match the live quotation on scanned orders."
        )
    top_codes = ", ".join(f"{code} ({n})" for code, n in code_counts.most_common(5)) or "none"
    sample = "; ".join(
        f"{it['order_code']}: {', '.join(it['codes'][:3])}" for it in items[:5]
    )
    return (
        f"{order_count} order(s) show commercial drift vs the quotation snapshot "
        f"({discrepancy_count} discrepancy line(s) total). "
        f"Most common codes: {top_codes}. "
        f"Examples: {sample}. "
        "Review each order's commercial alignment before changing price, quantity, or delivery."
    )


async def scan_commercial_drift_orders(
    db: AsyncSession,
    *,
    tenant_id: int,
    item_limit: int = _ITEM_LIMIT,
) -> list[dict[str, Any]]:
    """Return drifted orders (capped scan), newest first. Read-only."""
    lim = max(1, min(int(item_limit), _ITEM_LIMIT))
    o_stmt = (
        select(Order.id, Order.quotation_id, Order.commercial_snapshot_json)
        .where(
            Order.tenant_id == tenant_id,
            Order.quotation_id.isnot(None),
            Order.commercial_snapshot_json.isnot(None),
        )
        .order_by(Order.id.desc())
        .limit(_DRIFT_SCAN_CAP)
    )
    o_rows = (await db.execute(o_stmt)).all()
    if not o_rows:
        return []

    oids = [r.id for r in o_rows]
    qids = list({r.quotation_id for r in o_rows if r.quotation_id})
    orders_list = (
        await db.scalars(select(Order).where(Order.id.in_(oids), Order.tenant_id == tenant_id))
    ).all()
    omap = {o.id: o for o in orders_list}
    qmap = {
        q.id: q
        for q in (
            await db.scalars(select(Quotation).where(Quotation.id.in_(qids), Quotation.tenant_id == tenant_id))
        ).all()
        if qids
    }

    items: list[dict[str, Any]] = []
    for row in o_rows:
        oid, qid, snap = row.id, row.quotation_id, row.commercial_snapshot_json
        if not qid:
            continue
        order = omap.get(oid)
        q = qmap.get(qid)
        if not order or not q:
            continue
        disc = list_commercial_discrepancies(
            order=order,
            live_quotation=q,
            frozen=snap if isinstance(snap, dict) else {},
        )
        drift_lines = [d for d in disc if _is_commercial_drift_code(d.get("code"))]
        if not drift_lines:
            continue
        items.append(
            {
                "order_id": order.id,
                "order_code": order.order_code,
                "quotation_id": q.id,
                "quotation_code": q.quotation_code,
                "codes": [str(d.get("code") or "") for d in drift_lines],
                "discrepancies": [
                    {"code": str(d.get("code") or ""), "message": str(d.get("message") or "")}
                    for d in drift_lines
                ],
            }
        )
        if len(items) >= lim:
            break
    return items


async def build_commercial_drift_explain(
    db: AsyncSession,
    *,
    tenant_id: int,
    user_id: int | None = None,
    worded: bool = False,
    item_limit: int = _ITEM_LIMIT,
) -> dict[str, Any]:
    items = await scan_commercial_drift_orders(db, tenant_id=tenant_id, item_limit=item_limit)
    code_counts: Counter[str] = Counter()
    for it in items:
        code_counts.update(it["codes"])
    order_count = len(items)
    discrepancy_count = sum(len(it["discrepancies"]) for it in items)
    rules = _rules_text(
        order_count=order_count,
        discrepancy_count=discrepancy_count,
        code_counts=code_counts,
        items=items,
    )

    explain = rules
    source = "rules"
    if worded and order_count > 0:
        ai_text = await _try_worded_explain(
            db,
            tenant_id=tenant_id,
            user_id=user_id,
            order_count=order_count,
            discrepancy_count=discrepancy_count,
            code_counts=code_counts,
        )
        if ai_text:
            explain = ai_text
            source = "ai"

    return {
        "generated_at": _utc_now(),
        "scan_cap": _DRIFT_SCAN_CAP,
        "order_count": order_count,
        "discrepancy_count": discrepancy_count,
        "items": items,
        "explain": explain,
        "source": source,
    }


async def _try_worded_explain(
    db: AsyncSession,
    *,
    tenant_id: int,
    user_id: int | None,
    order_count: int,
    discrepancy_count: int,
    code_counts: Counter[str],
) -> str | None:
    """Optional plain-language summary. Count facts only; fall back to None on any failure."""
    try:
        from app.common.gemini_client import generate_text_for_tenant
        from app.modules.finance.ai_insights.facts import FactRow
        from app.modules.finance.ai_insights.validation import ValidationFailure, validate_answer
        from app.modules.ai_tool.llm_provider.prompt_sanitizer import (
            clamp_text_for_llm,
            redact_pii_for_external_provider,
        )
    except Exception:  # noqa: BLE001
        return None

    facts = [
        FactRow(id="orders_with_drift", label="orders with commercial drift", value=Decimal(order_count), unit="count"),
        FactRow(
            id="discrepancy_lines",
            label="discrepancy lines across those orders",
            value=Decimal(discrepancy_count),
            unit="count",
        ),
    ]
    for i, (code, n) in enumerate(code_counts.most_common(8)):
        # Fact labels must not embed digits that are not fact values (validation).
        safe_label = f"occurrences of drift code {code.replace('_', ' ').lower()}"
        facts.append(FactRow(id=f"code_{i}", label=safe_label, value=Decimal(n), unit="count"))

    fact_lines = "\n".join(f"- {f.id}: {f.label} = {f.value_text()} {f.unit}" for f in facts)
    prompt = (
        "You explain commercial drift (order frozen quotation snapshot vs live quotation) "
        "to a merchandising manager in plain, short English.\n"
        "Use ONLY the facts below. Never invent a number, price, date, or currency amount.\n"
        'Reply with JSON only: {"summary": "...", "findings": [{"text": "...", "fact_ids": ["id"]}]} '
        "with 1 to 3 findings. Every number must match a cited fact.\n"
        f"Facts:\n{fact_lines}\n"
    )
    prompt = clamp_text_for_llm(redact_pii_for_external_provider(prompt), max_chars=4000)

    try:
        raw = await generate_text_for_tenant(
            db,
            tenant_id,
            user_id,
            "merch_commercial_drift_explain",
            prompt,
        )
        if not raw:
            return None
        answer = validate_answer(str(raw), facts, [])
        parts = [answer.summary.strip()]
        for finding in answer.findings:
            text = (finding.get("text") or "").strip()
            if text:
                parts.append(text)
        return " ".join(parts).strip() or None
    except ValidationFailure:
        return None
    except Exception:  # noqa: BLE001 - AI is optional; never break the page
        return None
