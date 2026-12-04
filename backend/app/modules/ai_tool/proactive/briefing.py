"""Enterprise AI Phase 5: role-aware daily briefing (read-only, no LLM).

Built from KPI snapshot rows (Metric Registry, already permission-gated) plus the proactive monitors.
The role only changes ordering and how much is shown; it never unlocks data the user cannot already read.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

logger = logging.getLogger(__name__)

BRIEFING_METRICS = ("open_orders", "pending_approvals", "ar_ap_due", "cash_runway", "stock_valuation", "salary_cost", "mfg_capacity_7d")

# metric_id -> domain used for role priority
_DOMAIN = {
    "open_orders": "orders",
    "pending_approvals": "general",
    "ar_ap_due": "finance",
    "cash_runway": "finance",
    "stock_valuation": "inventory",
    "salary_cost": "hr",
    "mfg_capacity_7d": "production",
}
_ROLE_PRIORITY: dict[str, tuple[str, ...]] = {
    "admin": ("general", "finance", "orders", "production", "inventory", "hr"),
    "manager": ("general", "orders", "production", "finance", "inventory", "hr"),
    "finance": ("finance", "general", "orders", "inventory", "production", "hr"),
    "accountant": ("finance", "general", "orders", "inventory", "production", "hr"),
    "production": ("production", "orders", "inventory", "general", "finance", "hr"),
    "merchandiser": ("orders", "production", "inventory", "general", "finance", "hr"),
    "hr": ("hr", "general", "production", "orders", "finance", "inventory"),
}
_DEFAULT_PRIORITY = ("general", "orders", "production", "inventory", "finance", "hr")
MAX_KPIS = 8
MAX_MONITORS_SHOWN = 5


def _priority_for(role_name: str | None) -> tuple[str, ...]:
    return _ROLE_PRIORITY.get((role_name or "").strip().lower(), _DEFAULT_PRIORITY)


def build_briefing(
    role_name: str | None,
    kpis: list[dict[str, Any]],
    monitors: list[dict[str, Any]],
    today: date,
) -> dict[str, Any]:
    """Pure. ``kpis`` items: ``{"metric_id","label","value","unit"}``."""
    order = _priority_for(role_name)
    rank = {d: i for i, d in enumerate(order)}

    def key(k: dict[str, Any]) -> tuple[int, str]:
        return (rank.get(_DOMAIN.get(str(k.get("metric_id")), "general"), 99), str(k.get("metric_id")))

    shown_kpis = sorted((k for k in kpis if isinstance(k, dict)), key=key)[:MAX_KPIS]
    shown_monitors = list(monitors or [])[:MAX_MONITORS_SHOWN]
    lines = [f"{k.get('label')}: {k.get('value')}{(' ' + str(k.get('unit'))) if k.get('unit') else ''}" for k in shown_kpis]
    headline = (
        f"{len(shown_monitors)} item(s) need attention today." if shown_monitors else "No proactive alerts today."
    )
    return {
        "date": today.isoformat(),
        "role": (role_name or "user").strip().lower() or "user",
        "headline": headline,
        "kpis": shown_kpis,
        "kpi_lines": lines,
        "monitors": shown_monitors,
        "provenance": "Verified ERP figures (Metric Registry) and rule-based monitors; no AI model call.",
    }


async def collect_kpis(ctx: Any) -> list[dict[str, Any]]:
    from app.modules.ai_tool.agent.catalog import check_gate
    from app.modules.ai_tool.semantic.metric_registry import METRIC_REGISTRY

    out: list[dict[str, Any]] = []
    for metric in METRIC_REGISTRY:
        if metric.metric_id not in BRIEFING_METRICS:
            continue
        try:
            allowed, _reason = await check_gate(ctx, metric.tool_name, metric.gate)
            if not allowed:
                continue
            async with ctx.db.begin_nested():
                payload = await metric.compute(ctx)
        except Exception:  # noqa: BLE001
            logger.warning("briefing metric failed: %s", metric.metric_id, exc_info=True)
            continue
        if not isinstance(payload, dict) or payload.get("blocked"):
            continue
        first = (payload.get("kpis") or [None])[0]
        if isinstance(first, dict):
            out.append(
                {
                    "metric_id": metric.metric_id,
                    "label": str(first.get("label") or metric.label),
                    "value": str(first.get("value")),
                    "unit": str(first.get("unit") or ""),
                }
            )
    return out
