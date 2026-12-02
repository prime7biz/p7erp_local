"""P1-6 daily executive briefing: deterministic facts, template text, optional LLM rewrite behind a numeric guard.

Flow (read-only, nothing is written except the cache and the audit row written by the router):
1. Facts = non-financial counts from the existing KPI snapshot (`build_executive_kpi_snapshot`).
2. The template bullets are rendered from the facts. Every bullet links to the screen that shows the detail.
3. Optional (only when `daily_brief_llm_v1` is on and the caller asks for a rewrite): a small model rewrites the
   bullets. The rewrite is shown only when every number in it matches the facts (`check_numbers`). Otherwise the
   template is shown and `llm_rejected` is true.

Permissions: the facts are the same counts the dashboard attention summary already shows. No finance figures are
included, so nothing here needs finance access. Adding a finance fact later must check finance read first.

Known limits: the snapshot date uses the server date (existing KPI behaviour), not the tenant date. Only five
counts are briefed; there is no trend, forecast or per-order detail yet.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.gemini_client import generate_text_for_tenant
from app.database import safe_async_session_rollback
from app.modules.ai_tool.narrative_guard import check_numbers
from app.modules.dashboard.ai_services import build_executive_kpi_snapshot
from app.modules.dashboard.ai_summary_cache import (
    ai_summary_cache_key,
    get_cached_ai_summary,
    set_cached_ai_summary,
)

logger = logging.getLogger(__name__)

MAX_BULLETS = 5
MAX_LLM_CHARS = 1200
LLM_CACHE_TTL_SECONDS = 3600
DISCLAIMER = "Built from counts in P7 ERP. Open the linked screen before acting."

# (singular, plural) wording for each briefed count.
_NOUNS = {
    "order": ("order", "orders"),
    "approval": ("approval", "approvals"),
    "event": ("event", "events"),
    "case": ("case", "cases"),
}


def _noun(count: int, key: str) -> str:
    singular, plural = _NOUNS[key]
    return singular if count == 1 else plural


def daily_facts(snapshot: dict[str, Any]) -> dict[str, Any]:
    """The only numbers the briefing may use. Keys are stable; values are integers except `as_of`."""
    return {
        "as_of": str(snapshot.get("as_of") or ""),
        "orders_on_record": int(snapshot.get("active_orders") or 0),
        "orders_past_delivery_open": int(snapshot.get("orders_past_delivery_open") or 0),
        "pending_approvals_total": int(snapshot.get("pending_approvals_total") or 0),
        "open_downtime_events": int(snapshot.get("open_downtime_events") or 0),
        "open_trade_cases": int(snapshot.get("open_trade_cases") or 0),
    }


def template_bullets(facts: dict[str, Any]) -> list[dict[str, str]]:
    """Deterministic bullets. Each one names its source screen in `link`."""
    rows: list[dict[str, str]] = [
        {"text": f"Orders on record: {facts['orders_on_record']}.", "link": "/app/orders"},
    ]
    past = facts["orders_past_delivery_open"]
    if past > 0:
        rows.append(
            {
                "text": f"{past} open {_noun(past, 'order')} past the delivery date.",
                "link": "/app/orders",
            }
        )
    pending = facts["pending_approvals_total"]
    if pending > 0:
        rows.append({"text": f"{pending} {_noun(pending, 'approval')} waiting for action.", "link": "/app/approvals"})
    downtime = facts["open_downtime_events"]
    if downtime > 0:
        rows.append(
            {
                "text": f"{downtime} machine downtime {_noun(downtime, 'event')} still open.",
                "link": "/app/production",
            }
        )
    trade = facts["open_trade_cases"]
    if trade > 0:
        rows.append({"text": f"{trade} trade {_noun(trade, 'case')} still open.", "link": "/app/trade/cases"})
    if len(rows) == 1:
        rows.append({"text": "Nothing is overdue or waiting for action today.", "link": "/app/orders"})
    return rows[:MAX_BULLETS]


def narrative_text(bullets: list[dict[str, str]]) -> str:
    return "\n".join(f"- {b['text']}" for b in bullets)


def _llm_prompt(facts: dict[str, Any], draft: str) -> str:
    return (
        "You write a short daily owner briefing for a garment factory using P7 ERP.\n"
        "Rewrite the draft below into at most five short bullet points, each starting with '- '.\n"
        "Use only numbers that appear in the facts JSON. Do not add any number, date or time. Do not invent causes.\n\n"
        f"Facts JSON:\n{json.dumps(facts, sort_keys=True)}\n\nDraft:\n{draft}"
    )


def _guard_payload(passed: bool, checked: int, unmatched: list[str]) -> dict[str, Any]:
    return {"passed": passed, "checked": checked, "unmatched": unmatched[:20]}


def _llm_shape_ok(text: str) -> bool:
    """Bound the model output before the guard: short text and at most one line per bullet."""
    lines = [line for line in text.splitlines() if line.strip()]
    return len(text) <= MAX_LLM_CHARS and len(lines) <= MAX_BULLETS


async def build_daily_brief(
    db: AsyncSession,
    *,
    tenant_id: int,
    user_id: int | None,
    allow_llm: bool,
) -> dict[str, Any]:
    snapshot = await build_executive_kpi_snapshot(db, tenant_id)
    facts = daily_facts(snapshot)
    # The date is shown in the response but is not a count, so it is not a number the text may use.
    # Leaving it out stops "2026", "12" and "1" from passing the guard by accident.
    guard_facts = {k: v for k, v in facts.items() if k != "as_of"}
    bullets = template_bullets(facts)
    template_text = narrative_text(bullets)
    template_guard = check_numbers(template_text, guard_facts)

    narrative = template_text
    source = "template"
    guard = template_guard
    llm_rejected = False
    llm_error = False
    if allow_llm:
        key = ai_summary_cache_key(tenant_id, {"kind": "daily_brief_llm", "facts": facts, "draft": template_text})
        cached = await get_cached_ai_summary(key)
        candidate = cached.get("narrative") if isinstance(cached, dict) else None
        if not candidate:
            try:
                candidate = await generate_text_for_tenant(
                    db, tenant_id, user_id, "daily_brief", _llm_prompt(facts, template_text)
                )
            except Exception:
                # Fail closed to the template. Roll back so a failed DB step cannot poison the request.
                logger.exception("daily_brief_llm_failed tenant_id=%s", tenant_id)
                await safe_async_session_rollback(db)
                candidate = None
                llm_error = True
        if candidate:
            if not _llm_shape_ok(candidate):
                llm_rejected = True
                logger.warning("daily_brief_llm_rejected_shape tenant_id=%s chars=%s", tenant_id, len(candidate))
            else:
                candidate_guard = check_numbers(candidate, guard_facts)
                if candidate_guard.passed:
                    narrative = candidate
                    source = "llm"
                    guard = candidate_guard
                    if not cached:
                        await set_cached_ai_summary(key, {"narrative": candidate}, LLM_CACHE_TTL_SECONDS)
                else:
                    llm_rejected = True
                    logger.warning(
                        "daily_brief_llm_rejected tenant_id=%s unmatched=%s",
                        tenant_id,
                        candidate_guard.unmatched[:5],
                    )

    return {
        "as_of": facts["as_of"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "facts": facts,
        "bullets": bullets,
        "narrative": narrative,
        "narrative_source": source,
        "guard": _guard_payload(guard.passed, guard.checked, guard.unmatched),
        "llm_rejected": llm_rejected,
        "llm_error": llm_error,
        "disclaimer": DISCLAIMER,
    }
