"""Enterprise AI Phase 5: proactive monitors (read-only).

Collects a few existing signals (production anomalies, cash runway, overdue receivables/payables) through
the Metric Registry (same permission gates as chat) and turns them into a short, de-duplicated list with a
plain "impact" sentence. Impact text only restates verified numbers; it never invents amounts.
"""

from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation
from typing import Any

logger = logging.getLogger(__name__)

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
MONITOR_METRICS = ("mfg_anomalies", "cash_runway", "overdue_amounts")
MAX_MONITORS = 20


def _dec(v: Any) -> Decimal | None:
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return None


def monitors_from_signals(signals: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Pure: ``signals[metric_id]`` is that metric's ``data`` dict (already permission-checked)."""
    out: list[dict[str, Any]] = []

    anomalies = signals.get("mfg_anomalies")
    if anomalies:
        n = int(anomalies.get("anomalies") or 0)
        if n > 0:
            out.append(
                {
                    "key": "mfg_anomalies",
                    "severity": "high" if n >= 5 else "medium",
                    "title": f"{n} production anomal{'y' if n == 1 else 'ies'} detected",
                    "impact": f"{n} line or output anomal{'y was' if n == 1 else 'ies were'} flagged in the last {int(anomalies.get('days') or 7)} day(s); delivery dates may be at risk.",
                    "source_metric": "mfg_anomalies",
                    "href": "/app/control-tower?tab=predictions",
                }
            )

    cash = signals.get("cash_runway")
    if cash:
        runway = _dec(cash.get("runway_months"))
        net = _dec(cash.get("net_monthly"))
        if runway is not None and runway < Decimal("3"):
            out.append(
                {
                    "key": "cash_runway",
                    "severity": "high" if runway < Decimal("1") else "medium",
                    "title": f"Cash runway is {cash.get('runway_label') or runway}",
                    "impact": f"At the current net monthly movement ({cash.get('net_monthly')} {cash.get('currency') or ''}), cash may not cover upcoming payments.".replace("  ", " "),
                    "source_metric": "cash_runway",
                    "href": "/app/finance",
                }
            )
        elif net is not None and net < 0 and runway is None:
            out.append(
                {
                    "key": "cash_negative_net",
                    "severity": "low",
                    "title": "Net monthly cash movement is negative",
                    "impact": f"Net per month is {cash.get('net_monthly')} {cash.get('currency') or ''}.".replace("  ", " "),
                    "source_metric": "cash_runway",
                    "href": "/app/finance",
                }
            )

    overdue = signals.get("overdue_amounts")
    if overdue:
        parties = int(overdue.get("parties_overdue") or 0)
        total = _dec(overdue.get("total_overdue")) or Decimal("0")
        if parties > 0 and total > 0:
            out.append(
                {
                    "key": "overdue_amounts",
                    "severity": "medium",
                    "title": f"{parties} part{'y' if parties == 1 else 'ies'} with overdue bills",
                    "impact": f"Total overdue is {overdue.get('total_overdue')} {overdue.get('currency') or ''}.".replace("  ", " "),
                    "source_metric": "overdue_amounts",
                    "href": "/app/finance",
                }
            )

    return dedupe_monitors(out)


def dedupe_monitors(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One item per ``key`` (highest severity wins), sorted by severity then key, capped."""
    best: dict[str, dict[str, Any]] = {}
    for it in items:
        key = str(it.get("key") or "")
        if not key:
            continue
        cur = best.get(key)
        if cur is None or SEVERITY_ORDER.get(it.get("severity"), 9) < SEVERITY_ORDER.get(cur.get("severity"), 9):
            best[key] = it
    ordered = sorted(best.values(), key=lambda i: (SEVERITY_ORDER.get(i.get("severity"), 9), str(i.get("key"))))
    return ordered[:MAX_MONITORS]


async def collect_signals(ctx: Any) -> dict[str, dict[str, Any]]:
    """Read each monitor metric the user is allowed to see. A failing metric is skipped, never fatal."""
    from app.modules.ai_tool.agent.catalog import check_gate
    from app.modules.ai_tool.semantic.metric_registry import METRIC_REGISTRY

    signals: dict[str, dict[str, Any]] = {}
    for metric in METRIC_REGISTRY:
        if metric.metric_id not in MONITOR_METRICS:
            continue
        try:
            allowed, _reason = await check_gate(ctx, metric.tool_name, metric.gate)
            if not allowed:
                continue
            async with ctx.db.begin_nested():
                payload = await metric.compute(ctx)
        except Exception:  # noqa: BLE001
            logger.warning("proactive monitor metric failed: %s", metric.metric_id, exc_info=True)
            continue
        if isinstance(payload, dict) and not payload.get("blocked") and isinstance(payload.get("data"), dict):
            signals[metric.metric_id] = payload["data"]
    return signals


async def build_monitors(ctx: Any) -> list[dict[str, Any]]:
    return monitors_from_signals(await collect_signals(ctx))
