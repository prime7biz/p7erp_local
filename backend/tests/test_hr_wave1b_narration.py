"""Wave 1B: HR payroll anomaly + salary-cost narration + manpower remediation hints.

Run: docker compose exec -T backend pytest tests/test_hr_wave1b_narration.py -q
"""

from __future__ import annotations

from app.modules.ai_tool.ai_payroll_anomaly_service import narrate_payroll_anomalies
from app.modules.hr.salary_cost_service import narrate_salary_cost
from app.modules.hr_manpower.quota_guard import _quota_detail, _quota_remediation_hints


def test_narrate_payroll_anomalies_empty():
    out = narrate_payroll_anomalies({"run_id": 1, "anomalies": [], "count": 0})
    assert out["source"] == "rules"
    assert "No payroll anomalies" in out["summary"]


def test_narrate_payroll_anomalies_counts():
    out = narrate_payroll_anomalies(
        {
            "run_id": 9,
            "count": 2,
            "anomalies": [
                {
                    "severity": "critical",
                    "code": "NEGATIVE_NET",
                    "suggested_fix": "Review deductions",
                },
                {"severity": "high", "code": "SALARY_SPIKE", "suggested_fix": "Confirm OT"},
            ],
        }
    )
    assert "2 payroll anomalies" in out["summary"]
    assert any("critical" in f for f in out["findings"])
    assert any("negative net" in f for f in out["findings"])


def test_narrate_salary_cost_repeats_totals():
    out = narrate_salary_cost(
        {
            "allowed": True,
            "as_of": "2026-05-15",
            "headcount_costed": 12,
            "headcount_without_salary": 2,
            "truncated": False,
            "totals": {
                "monthly_salary_bill": "1000.0000",
                "accrued_salary_to_date": "500.0000",
            },
            "by_department": [{"name": "Cutting", "monthly_salary": "600.0000"}],
        }
    )
    assert out["source"] == "rules"
    assert "1000.0000" in out["summary"]
    assert "500.0000" in out["summary"]
    assert any("no salary assignment" in f for f in out["findings"])
    assert any("Cutting" in f for f in out["findings"])


def test_quota_detail_includes_remediation_hints():
    detail = _quota_detail("MANPOWER_QUOTA_EXCEEDED", message="blocked", present=5)
    assert detail["code"] == "MANPOWER_QUOTA_EXCEEDED"
    assert detail["present"] == 5
    hints = detail["remediation_hints"]
    assert isinstance(hints, list) and len(hints) >= 2
    assert _quota_remediation_hints("MANPOWER_QUOTA_UNDEFINED")
