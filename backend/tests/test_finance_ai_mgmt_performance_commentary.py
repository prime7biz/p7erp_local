"""Management Performance company Overview → finance AI commentary (read-only).

Needs both `finance_ai_insights_v2` and `mgmt_performance_v1` (strict true). Company-money gate matches
GET /mgmt-performance/summary (`finance.mgmt_performance.view` / admin / manager). Cost-centre owners get 403.

Run: docker compose exec -T backend pytest tests/test_finance_ai_mgmt_performance_commentary.py -q
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.finance.ai_insights.facts import FactBook, extract_mgmt_performance, merge_metrics
from app.modules.finance.ai_insights.rules import build_deterministic
from app.modules.finance.ai_insights.schemas import CommentaryRequest
from app.modules.finance.ai_insights import service as ai_service
from tests.benchmark_fixtures import api_client
from tests.mgmt_performance_fixtures import FLAG, VIEW, add_manager, add_user, cash_account, cost_center, expense_account, mp_tenant, spend

URL = "/api/v1/finance/statements/commentary"
AI_FLAGS = {"finance_ai_insights_v2": True, FLAG: True}
BODY = {
    "report": "mgmt_performance",
    "from_date": "2030-03-01",
    "to_date": "2030-03-31",
    "use_ai": False,
}


def test_extract_mgmt_performance_keeps_posted_and_estimate_apart():
    resp = SimpleNamespace(
        accounting_profit={"nett_result": "-1500.0000", "gross_result": "0"},
        fg_contribution={"net_contribution": "76000.0000", "contribution_pct": "35.0000"},
        opex={"budget": "100000", "actual": "40000", "forecast": "90000"},
        forecast_result={"so_far": "-14000", "with_pipeline": "5000"},
        budget_status_counts={"FAILED": 1, "WARNING": 2},
        targets={"break_even_value": "260000", "remaining_production_value": "40000", "marketing_gap_value": "0"},
    )
    specs = extract_mgmt_performance(resp)
    by_key = {s.key: s for s in specs}
    assert by_key["mp_accounting_nett"].value == Decimal("-1500.0000")
    assert by_key["mp_accounting_nett"].kind == "headline"
    assert "posted" in by_key["mp_accounting_nett"].label.lower()
    assert by_key["mp_fg_net_contribution"].value == Decimal("76000.0000")
    assert "estimate" in by_key["mp_fg_net_contribution"].label.lower()
    assert by_key["mp_budget_failed"].unit == "count"
    assert by_key["mp_budget_failed"].value == Decimal(1)
    assert by_key["mp_budget_failed"].kind == "alert"

    book = FactBook(None)
    merge_metrics(book, specs, None)
    summary, findings = build_deterministic(book, currency="BDT")
    assert summary
    assert any("Accounting nett" in f["text"] for f in findings)
    assert any("failed" in f["text"].lower() for f in findings)
    assert all(f["fact_ids"] for f in findings)


@pytest.mark.asyncio
async def test_mgmt_commentary_flag_off_is_404(db_session_integration):
    db = db_session_integration
    tenant, user, _role = await mp_tenant(db, flags={FLAG: True, "finance_ai_insights_v2": False}, permissions=VIEW)
    manager = await add_manager(db, tenant)
    await db.commit()
    async with api_client(db, tenant, manager) as ac:
        r = await ac.post(URL, json=BODY)
    assert r.status_code == 404

    tenant2, _u, _r = await mp_tenant(db, flags={"finance_ai_insights_v2": True, FLAG: False}, permissions=VIEW)
    manager2 = await add_manager(db, tenant2)
    await db.commit()
    async with api_client(db, tenant2, manager2) as ac:
        r = await ac.post(URL, json=BODY)
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_mgmt_commentary_company_view_required(db_session_integration):
    db = db_session_integration
    # Finance AI allowed, but only a cost-centre owner (no company money key) — must not see Overview facts.
    tenant, owner, _role = await mp_tenant(
        db,
        flags=AI_FLAGS,
        permissions={"finance.access": True, "ai.tools.finance.read": True, "finance.mis_report.view": True},
    )
    await cost_center(db, tenant, owner=owner)
    await db.commit()
    async with api_client(db, tenant, owner) as ac:
        r = await ac.post(URL, json=BODY)
    assert r.status_code == 403, r.text
    assert "mgmt_performance" in (r.json().get("detail") or "").lower() or "permission" in (r.json().get("detail") or "").lower()


@pytest.mark.asyncio
async def test_mgmt_commentary_deterministic_happy_path(db_session_integration):
    db = db_session_integration
    tenant, _plain, _role = await mp_tenant(db, flags=AI_FLAGS, permissions={})
    manager = await add_manager(db, tenant)
    viewer = await add_user(db, tenant, {**VIEW, "ai.tools.finance.read": True, "finance.access": True, "finance.mis_report.view": True})
    expense = await expense_account(db, tenant, "UTILITIES")
    cash = await cash_account(db, tenant)
    await spend(db, tenant, expense, cash, date(2030, 3, 10), "1500.00")
    await db.commit()

    async with api_client(db, tenant, manager) as ac:
        r = await ac.post(URL, json=BODY)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["report"] == "mgmt_performance"
    assert data["source"] == "deterministic"
    assert data["facts"]
    ids = {f["id"] for f in data["facts"]}
    assert "mp_accounting_nett_current" in ids
    assert "mp_opex_forecast_current" in ids
    assert any(f["id"] == "mp_accounting_nett_current" and Decimal(f["value"]) != 0 for f in data["facts"])

    # Explicit view permission (non-manager) also works; comparison is dropped like control_tower.
    async with api_client(db, tenant, viewer) as ac:
        r2 = await ac.post(URL, json={**BODY, "comparison": "previous_period"})
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert body2["period"]["comparison"] == "none"
    assert body2["period"].get("previous_from_date") is None
    assert any("comparison" in (n or "").lower() for n in (body2.get("notes") or []))

    await db.refresh(tenant)
    await db.refresh(manager)
    req = CommentaryRequest(
        report="mgmt_performance",
        from_date=date(2030, 3, 1),
        to_date=date(2030, 3, 31),
        use_ai=False,
    )
    out = await ai_service.build_commentary(db, tenant, manager, req, audit=False)
    assert out.summary
    assert out.findings
