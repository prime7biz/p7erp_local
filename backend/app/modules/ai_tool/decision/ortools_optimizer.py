"""Enterprise AI Phase 4: bounded optimizer stub (OR-Tools, optional, ZERO ERP writes).

Small allocation problem: assign a quantity across lines with per-line capacity to maximise a per-unit
value. Returns a ``Recommendation`` (advice a human may act on) or ``Unavailable`` when OR-Tools is not
installed. The method is stated in ``method_note``. Nothing is saved anywhere.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

MAX_LINES = 50
SCALE = 100  # OR-Tools LP works in floats; amounts are rounded back to 2 decimals


def ortools_available() -> bool:
    try:
        from ortools.linear_solver import pywraplp  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


def unavailable(reason: str = "OR-Tools is not installed on this server.") -> dict[str, Any]:
    return {"kind": "Unavailable", "reason": reason, "writes_erp_data": False}


def validate_problem(lines: Any, total_quantity: Any) -> str | None:
    if not isinstance(lines, list) or not lines:
        return "lines must be a non-empty list"
    if len(lines) > MAX_LINES:
        return f"at most {MAX_LINES} lines"
    for ln in lines:
        if not isinstance(ln, dict):
            return "each line must be an object"
        try:
            if float(ln.get("capacity", -1)) < 0 or float(ln.get("value_per_unit", 0)) != float(ln.get("value_per_unit", 0)):
                return "capacity must be >= 0 and value_per_unit numeric"
        except (TypeError, ValueError):
            return "capacity and value_per_unit must be numbers"
    try:
        if float(total_quantity) <= 0:
            return "total_quantity must be positive"
    except (TypeError, ValueError):
        return "total_quantity must be a number"
    return None


def run_bounded_optimize(lines: Any, total_quantity: Any) -> dict[str, Any]:
    err = validate_problem(lines, total_quantity)
    if err:
        return {"kind": "Invalid", "reason": err, "writes_erp_data": False}
    try:
        from ortools.linear_solver import pywraplp
    except Exception:  # noqa: BLE001 - optional dependency
        return unavailable()

    solver = pywraplp.Solver.CreateSolver("GLOP")
    if solver is None:
        return unavailable("OR-Tools LP solver could not start.")
    qty = float(total_quantity)
    vars_ = [solver.NumVar(0.0, float(ln["capacity"]), f"x{i}") for i, ln in enumerate(lines)]
    solver.Add(sum(vars_) <= qty)
    solver.Maximize(sum(float(ln.get("value_per_unit", 0)) * v for ln, v in zip(lines, vars_)))
    status = solver.Solve()
    if status != pywraplp.Solver.OPTIMAL:
        return {"kind": "Invalid", "reason": "No optimal solution for these limits.", "writes_erp_data": False}
    plan = [
        {"line": str(ln.get("name") or f"line_{i + 1}"), "quantity": round(v.solution_value(), 2)}
        for i, (ln, v) in enumerate(zip(lines, vars_))
    ]
    return {
        "kind": "Recommendation",
        "method_note": "Linear program (OR-Tools GLOP): maximise total value within each line's capacity and the total quantity.",
        "plan": plan,
        "allocated_quantity": round(sum(p["quantity"] for p in plan), 2),
        "objective_value": round(solver.Objective().Value(), 2),
        "writes_erp_data": False,
        "provenance": "Recommendation (advice only; nothing was saved)",
    }
