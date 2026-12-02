"""Wave 1B: portal Q&A / financier alert explain / weekly guard / admin readiness (unit + light HTTP).

Run: docker compose exec -T backend pytest tests/test_wave1b_portals_reports_admin.py -q
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from types import SimpleNamespace

from app.common.auth import get_current_user
from app.common.tenant import require_tenant
from app.database import get_db
from app.external_access.customer_portal.ai_qa_service import answer_customer_qa
from app.external_access.financier_portal.alert_explain import explain_financier_alert
from app.main import app
from app.modules.ai_tool.weekly_report_service import guard_weekly_narrative, rules_weekly_narrative
from app.modules.dashboard.ai_services import _rules_ai_brief
from app.modules.settings.admin_readiness_service import explain_rbac_role

from tests.go_live_fixtures import seed_inventory_chain


def test_rules_weekly_and_brief_use_snapshot_numbers():
    snap = {
        "week_label": "2026-05-05 to 2026-05-11",
        "active_orders": 12,
        "pending_approvals_total": 3,
        "orders_past_delivery_open": 1,
        "open_trade_cases": 0,
    }
    rules = rules_weekly_narrative(snap)
    assert "12" in rules and "3" in rules
    text, source = guard_weekly_narrative("We have 99 mystery orders.", snap)
    assert source == "rules" and "12" in text
    ok, src = guard_weekly_narrative(
        "Active orders on record: 12. Pending approvals: 3. Open orders past delivery date: 1.",
        snap,
    )
    assert src == "ai" and "12" in ok
    brief = _rules_ai_brief(snap)
    assert "12" in brief and "3" in brief


def test_financier_alert_explain_and_customer_qa():
    out = explain_financier_alert(
        {
            "code": "FACILITY_EMI_OVERDUE",
            "severity": "high",
            "title": "Facility repayment overdue",
            "detail": "Installment #2 due 2026-04-01",
        }
    )
    assert out["source"] == "rules"
    assert "Installment #2" in out["summary"]
    assert len(out["findings"]) >= 2

    qa = answer_customer_qa("How many orders are open?", {"open_orders": 4, "pending_approvals": 2})
    assert qa["source"] == "rules"
    assert qa["facts_used"]["open_orders"] == 4
    assert any("open orders: 4" in f for f in qa["findings"])

    # Labels must match dashboard metric names (not misleading aliases).
    qa2 = answer_customer_qa(
        "shipments?",
        {"ready_to_ship": 5, "delayed_items": 2, "open_orders": 1, "pending_approvals": 0},
    )
    assert any("ready to ship: 5" in f for f in qa2["findings"])
    assert any("delayed items: 2" in f for f in qa2["findings"])
    assert not any("shipments in transit" in f for f in qa2["findings"])
    assert not any("orders awaiting response" in f for f in qa2["findings"])


def test_explain_rbac_role_counts():
    role = SimpleNamespace(
        id=7,
        name="operator",
        permissions={"inventory.access": True, "finance.access": False, "merch.bom.approve": True},
    )
    out = explain_rbac_role(role)
    assert out["role_id"] == 7
    assert out["allow_count"] == 2
    assert out["deny_count"] == 1
    assert out["source"] == "rules"


async def _api_client(db, tenant, user):
    async def override_db():
        yield db

    async def override_user():
        return user

    async def override_tenant():
        return tenant

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[require_tenant] = override_tenant
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Tenant-Id": str(tenant.id)},
    )


def _clear():
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(require_tenant, None)


@pytest.mark.asyncio
async def test_admin_readiness_http(db_session_integration):
    db = db_session_integration
    tenant, user, _wh, _vendor, _item = await seed_inventory_chain(db)
    # seed_inventory_chain users are typically admin/manager for inventory work
    try:
        async with await _api_client(db, tenant, user) as ac:
            res = await ac.get("/api/v1/settings/admin-readiness")
            # Non-admin may 403; admin 200
            assert res.status_code in (200, 403), res.text
            if res.status_code == 200:
                body = res.json()
                assert "checks" in body and body.get("source") == "rules"
                assert "summary" in body
    finally:
        _clear()
