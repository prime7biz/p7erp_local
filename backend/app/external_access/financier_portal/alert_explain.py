"""Rules-only per-alert explain for the Financier Portal (Wave 1B). Never invents money."""

from __future__ import annotations

from typing import Any


_HINTS: dict[str, list[str]] = {
    "FACILITY_EMI_OVERDUE": [
        "Open the facility schedule and confirm the overdue installment amount and due date.",
        "Ask the manufacturer for the repayment voucher or bank advice before escalating.",
    ],
    "FACILITY_UTILIZATION_HIGH": [
        "Review outstanding utilisations against the sanctioned limit.",
        "Check whether new drawdowns should wait until repayments clear.",
    ],
}


def explain_financier_alert(alert: dict[str, Any]) -> dict[str, Any]:
    code = str(alert.get("code") or "UNKNOWN")
    title = str(alert.get("title") or code.replace("_", " ").title())
    detail = str(alert.get("detail") or "").strip()
    severity = str(alert.get("severity") or "medium")
    findings = [detail] if detail else []
    findings.extend(_HINTS.get(code, ["Review the linked facility or order in the portal for the evidence."]))
    summary = f"{title} ({severity}). {detail}" if detail else f"{title} ({severity})."
    return {
        "code": code,
        "severity": severity,
        "summary": summary[:500],
        "findings": findings[:6],
        "source": "rules",
        "warn_only": True,
    }
