"""Enterprise AI Phase 2: diagnostic advisor (pure function, no LLM, no database).

Input: verified KPI dicts (``{"metric_id", "label", "value", "previous", "unit"}``) already computed by the
Metric Registry. Output: three lists of plain sentences.

- ``verified_causes``: only what the numbers directly prove (a metric moved, with the verified before/after).
- ``correlations``: two verified metrics moved in the same period (not a claim of cause).
- ``hypotheses``: clearly labelled ideas to check; they contain no numbers the input did not supply.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

# Metric pairs where a move in one is commonly worth checking against the other (hypotheses only).
_HYPOTHESIS_HINTS: dict[tuple[str, str], str] = {
    ("open_orders", "mfg_capacity_week"): "Check whether capacity is keeping up with the number of open orders.",
    ("ar_ap_due", "cash_runway"): "Check whether receivable and payable due dates explain the cash runway change.",
    ("salary_cost", "budget_vs_actual"): "Check whether the salary cost change explains the budget variance.",
    ("stock_valuation", "ar_ap_due"): "Check whether stock build-up is tied to unpaid supplier bills.",
}


def _dec(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _direction(current: Decimal, previous: Decimal) -> str:
    if current > previous:
        return "up"
    if current < previous:
        return "down"
    return "flat"


def build_diagnostic_blocks(kpis: list[dict[str, Any]]) -> dict[str, list[str]]:
    verified: list[str] = []
    moved: dict[str, str] = {}
    for k in kpis or []:
        if not isinstance(k, dict):
            continue
        mid = str(k.get("metric_id") or "").strip()
        label = str(k.get("label") or mid or "Metric")
        cur, prev = _dec(k.get("value")), _dec(k.get("previous"))
        if cur is None or prev is None:
            continue
        direction = _direction(cur, prev)
        if direction == "flat":
            continue
        unit = str(k.get("unit") or "").strip()
        suffix = f" {unit}" if unit else ""
        verified.append(f"{label} moved {direction}: {prev}{suffix} before, {cur}{suffix} now (verified from ERP data).")
        if mid:
            moved[mid] = direction

    ids = sorted(moved)
    correlations = [
        f"{a} and {b} both changed in this period ({moved[a]} / {moved[b]}); this is a co-movement, not proof of cause."
        for i, a in enumerate(ids)
        for b in ids[i + 1:]
    ]

    hypotheses: list[str] = []
    for (a, b), text in _HYPOTHESIS_HINTS.items():
        if a in moved and b in moved:
            hypotheses.append(f"Hypothesis (unverified): {text}")
    if verified and not hypotheses:
        hypotheses.append("Hypothesis (unverified): review recent documents in the affected module for the reason.")

    return {"verified_causes": verified, "correlations": correlations, "hypotheses": hypotheses}
