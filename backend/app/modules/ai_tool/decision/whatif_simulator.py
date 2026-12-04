"""Enterprise AI Phase 4: What-If simulator (pure Python, in memory, ZERO ERP writes).

Inputs are a baseline the caller already verified (numbers from ERP) plus percentage / day deltas.
Output is always labelled ``Hypothetical scenario``; it is never stored in an ERP table and must never be
presented as an actual or a forecast. Money is Decimal and returned as 4-decimal strings.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

PROVENANCE = "Hypothetical scenario"
MAX_PCT = Decimal("500")
MIN_PCT = Decimal("-100")
MAX_DELAY_DAYS = 365


class WhatIfError(ValueError):
    pass


def _dec(name: str, value: Any, default: str = "0") -> Decimal:
    if value is None or value == "":
        return Decimal(default)
    if isinstance(value, bool):
        raise WhatIfError(f"{name} must be a number")
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise WhatIfError(f"{name} must be a number") from None


def _pct(name: str, value: Any) -> Decimal:
    d = _dec(name, value)
    if d < MIN_PCT or d > MAX_PCT:
        raise WhatIfError(f"{name} must be between {MIN_PCT} and {MAX_PCT}")
    return d


def _q4(v: Decimal) -> str:
    return str(v.quantize(Decimal("0.0001")))


@dataclass(frozen=True)
class Baseline:
    revenue: Decimal
    salary_cost: Decimal
    fabric_cost: Decimal
    other_cost: Decimal
    efficiency_pct: Decimal  # e.g. 55
    delivery_delay_days: int = 0


def parse_baseline(raw: dict[str, Any]) -> Baseline:
    eff = _dec("efficiency_pct", raw.get("efficiency_pct"), "100")
    if eff <= 0 or eff > 200:
        raise WhatIfError("efficiency_pct must be between 0 and 200")
    return Baseline(
        revenue=_dec("revenue", raw.get("revenue")),
        salary_cost=_dec("salary_cost", raw.get("salary_cost")),
        fabric_cost=_dec("fabric_cost", raw.get("fabric_cost")),
        other_cost=_dec("other_cost", raw.get("other_cost")),
        efficiency_pct=eff,
        delivery_delay_days=int(_dec("delivery_delay_days", raw.get("delivery_delay_days"))),
    )


def run_whatif(baseline: dict[str, Any], scenario: dict[str, Any]) -> dict[str, Any]:
    """Apply salary %, fabric cost %, efficiency % and extra delay days to the baseline."""
    base = parse_baseline(baseline)
    salary_pct = _pct("salary_pct", scenario.get("salary_pct"))
    fabric_pct = _pct("fabric_cost_pct", scenario.get("fabric_cost_pct"))
    eff_pct = _pct("efficiency_pct", scenario.get("efficiency_pct"))
    delay = int(_dec("delay_days", scenario.get("delay_days")))
    if delay < 0 or delay > MAX_DELAY_DAYS:
        raise WhatIfError(f"delay_days must be between 0 and {MAX_DELAY_DAYS}")

    hundred = Decimal("100")
    new_salary = base.salary_cost * (hundred + salary_pct) / hundred
    new_fabric = base.fabric_cost * (hundred + fabric_pct) / hundred
    new_eff = base.efficiency_pct * (hundred + eff_pct) / hundred
    # Lower efficiency means the same output needs proportionally more labour time.
    labour_factor = base.efficiency_pct / new_eff if new_eff > 0 else Decimal("0")
    new_salary_eff = new_salary * labour_factor if new_eff > 0 else new_salary

    base_total = base.salary_cost + base.fabric_cost + base.other_cost
    new_total = new_salary_eff + new_fabric + base.other_cost
    base_margin = base.revenue - base_total
    new_margin = base.revenue - new_total

    def pct_of_revenue(v: Decimal) -> str | None:
        return _q4(v * hundred / base.revenue) if base.revenue > 0 else None

    return {
        "provenance": PROVENANCE,
        "writes_erp_data": False,
        "baseline": {
            "total_cost": _q4(base_total),
            "margin": _q4(base_margin),
            "margin_pct": pct_of_revenue(base_margin),
            "efficiency_pct": _q4(base.efficiency_pct),
            "delivery_delay_days": base.delivery_delay_days,
        },
        "scenario": {
            "total_cost": _q4(new_total),
            "margin": _q4(new_margin),
            "margin_pct": pct_of_revenue(new_margin),
            "efficiency_pct": _q4(new_eff),
            "delivery_delay_days": base.delivery_delay_days + delay,
        },
        "delta": {
            "total_cost": _q4(new_total - base_total),
            "margin": _q4(new_margin - base_margin),
            "delivery_delay_days": delay,
        },
        "assumptions": [
            "Percent changes apply to the supplied baseline only.",
            "Labour cost scales inversely with efficiency.",
            "Delay days are added to the supplied delay; no calendar or penalty terms are modelled.",
        ],
    }
