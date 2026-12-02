"""AI chatbot power-up: new read tools, tutorials, suggestions, fallback reason.

Run:
docker compose exec backend pytest -q tests/test_ai_agent_power_up.py
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.models.commercial import MasterContract, ProformaInvoice
from app.models.inventory import GoodsReceiving
from app.modules.ai_tool.agent import catalog
from app.modules.ai_tool.agent.catalog import AgentContext
from app.modules.ai_tool.agent.data_reads import (
    get_commercial_summary,
    search_commercial,
    search_inventory_docs,
)
from app.modules.ai_tool.agent.suggestions import build_agent_suggestions
from app.modules.ai_tool.agent.tutorial_search import reload_catalog, search_tutorials
from app.modules.ai_tool.agent.loop import AgentOutcome
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.test_ai_agent_mode import _ask, _enable_agent, _user_with_role, agent_env, use_model  # noqa: F401


@pytest.mark.asyncio
async def test_search_commercial_tenant_isolation(db_session_integration):
    db = db_session_integration
    t1, _u1, _ = await create_admin_tenant_with_user(db)
    t2, _u2, _ = await create_admin_tenant_with_user(db)
    pi = ProformaInvoice(
        tenant_id=t1.id,
        reference=f"PI-AGT-{uuid.uuid4().hex[:6]}",
        status="DRAFT",
        direction="EXPORT",
    )
    db.add(pi)
    await db.flush()

    hit = await search_commercial(db, tenant_id=t1.id, query=pi.reference[:8])
    assert any(i["id"] == pi.id for i in hit["data"]["items"])

    miss = await search_commercial(db, tenant_id=t2.id, query=pi.reference)
    assert miss["data"]["items"] == []

    other = await get_commercial_summary(
        db, tenant_id=t2.id, kind="proforma_invoice", record_id=pi.id
    )
    assert other["summary"] == "Record not found."


@pytest.mark.asyncio
async def test_search_inventory_docs_and_cross_tenant(db_session_integration):
    db = db_session_integration
    t1, _u1, _ = await create_admin_tenant_with_user(db)
    t2, _u2, _ = await create_admin_tenant_with_user(db)
    code = f"GRN-AGT-{uuid.uuid4().hex[:6]}"
    grn = GoodsReceiving(
        tenant_id=t1.id,
        grn_code=code,
        status="DRAFT",
        received_date=date.today(),
    )
    db.add(grn)
    await db.flush()

    hit = await search_inventory_docs(db, tenant_id=t1.id, query=code[:8], kind="goods_receiving")
    assert any(i["id"] == grn.id for i in hit["data"]["items"])

    miss = await search_inventory_docs(db, tenant_id=t2.id, query=code)
    assert miss["data"]["items"] == []


@pytest.mark.asyncio
async def test_search_tutorials_finds_grn_help():
    reload_catalog()
    out = search_tutorials("how do I create a GRN")
    assert out["data"]["items"], "expected tutorial catalog hits for GRN"
    assert all(str(c["href"]).startswith("/app/tutorials/") for c in out["citations"])


@pytest.mark.asyncio
async def test_search_tutorials_gatepass_and_bangla_accounts():
    """User spellings from the live chat: 'gatepass' and Bangla 'accounts er entry'."""
    reload_catalog()
    gp = search_tutorials("how do i create a gatepass")
    ids = [i["id"] for i in gp["data"]["items"]]
    assert "inv-challan-gatepass" in ids or any("gate" in str(i.get("title") or "").lower() for i in gp["data"]["items"])
    acct = search_tutorials("ami kivabe accounts er entry dibo?")
    ids2 = [i["id"] for i in acct["data"]["items"]]
    assert "fin-voucher-entry" in ids2 or any("voucher" in str(i.get("title") or "").lower() for i in acct["data"]["items"])


@pytest.mark.asyncio
async def test_agent_tool_search_tutorials_via_catalog(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    ctx = AgentContext(db=db, tenant=tenant, user=user, session_id=0, message_id=None, request_id="t")
    tool = catalog.AGENT_TOOLS["search_tutorials"]
    out = await tool.handler(ctx, {"query": "AI assistant agent mode"})
    assert "tutorial" in out["summary"].lower() or out["data"].get("items")


@pytest.mark.asyncio
async def test_suggestions_flag_off_by_default(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    outcome = AgentOutcome(
        text="ok",
        model="test",
        citations=[{"label": "Order X", "href": "/app/orders/1", "record_type": "order"}],
    )
    assert build_agent_suggestions(tenant=tenant, outcome=outcome, prompt="show order") == []

    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_chat_suggestions_v1": True}
    await db.flush()
    chips = build_agent_suggestions(tenant=tenant, outcome=outcome, prompt="how do I create a GRN")
    assert chips
    assert chips[0]["href"].startswith("/app/")
    assert any(c.get("href") == "/app/tutorials" for c in chips)


@pytest.mark.asyncio
async def test_agent_fallback_sets_visible_reason(db_session_integration, agent_env, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    await _enable_agent(db, tenant)
    use_model(monkeypatch, [RuntimeError("HTTP 500")])

    resp = await _ask(db, tenant, user, "show delayed orders")
    meta = resp.assistant_message.content_json or {}
    assert meta.get("mode") != "agent"
    assert "simpler answer" in str(meta.get("fallback_reason") or "").lower()


@pytest.mark.asyncio
async def test_new_tools_registered_and_read_only():
    names = set(catalog.AGENT_TOOLS)
    for required in (
        "search_commercial",
        "get_commercial_summary",
        "search_inventory_docs",
        "get_inventory_doc_summary",
        "get_employee_ops_summary",
        "stock_aging_summary",
        "mfg_cost_at_completion",
        "mfg_cash_requirement",
        "mgmt_performance_summary",
        "search_tutorials",
    ):
        assert required in names
    # No write-named tools
    assert not any("propose" in n or "create" in n or "post" in n for n in names)


@pytest.mark.asyncio
async def test_master_contract_search(db_session_integration):
    db = db_session_integration
    tenant, _u, _ = await create_admin_tenant_with_user(db)
    ref = f"MSC-AGT-{uuid.uuid4().hex[:6]}"
    row = MasterContract(
        tenant_id=tenant.id,
        contract_type="EXPORT_LC",
        reference=ref,
        status="DRAFT",
        lc_number=f"LC-{uuid.uuid4().hex[:6]}",
    )
    db.add(row)
    await db.flush()
    out = await search_commercial(db, tenant_id=tenant.id, query=ref, kind="master_contract")
    assert any(i["id"] == row.id for i in out["data"]["items"])


@pytest.mark.asyncio
async def test_mfg_money_tools_blocked_without_finance_view(db_session_integration):
    """may_view_mfg_finance must deny cost/cash tools for a weak finance role."""
    db = db_session_integration
    tenant, _admin, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        "manufacturing_intelligence_v1": True,
        "mfg_cost_intelligence_v1": True,
        "mfg_financial_readiness_v1": True,
    }
    await db.flush()
    analyst = await _user_with_role(
        db,
        tenant,
        role_name="analyst",
        permissions={
            "ai.read": True,
            "ai.tools.finance.read": True,
            "finance.access": True,
            # missing finance.mis_report.view → may_view_mfg_finance false
        },
    )
    ctx = AgentContext(db=db, tenant=tenant, user=analyst, session_id=0, message_id=None, request_id="money")
    cost = await catalog.AGENT_TOOLS["mfg_cost_at_completion"].handler(ctx, {"order_id": 1})
    cash = await catalog.AGENT_TOOLS["mfg_cash_requirement"].handler(ctx, {"horizon_days": 30})
    assert cost.get("blocked") is True
    assert cash.get("blocked") is True
    assert "not available" in str(cost.get("summary") or "").lower()
    assert not cost.get("data") or cost["data"] == {} or cost["data"].get("blocked")


@pytest.mark.asyncio
async def test_mgmt_performance_summary_denied_without_view(db_session_integration):
    db = db_session_integration
    tenant, _admin, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "mgmt_performance_v1": True}
    await db.flush()
    clerk = await _user_with_role(
        db,
        tenant,
        role_name="clerk",
        permissions={"ai.read": True, "ai.tools.finance.read": True, "finance.access": True},
    )
    ctx = AgentContext(db=db, tenant=tenant, user=clerk, session_id=0, message_id=None, request_id="mgmt")
    out = await catalog.AGENT_TOOLS["mgmt_performance_summary"].handler(ctx, {})
    assert out["data"].get("allowed") is False or "not available" in out["summary"].lower()


@pytest.mark.asyncio
async def test_agent_tools_are_all_read_handlers():
    """Every catalog tool uses Gate + handler; none are named like write verbs beyond known suggest_* reads."""
    write_ish = ("create_", "update_", "delete_", "post_", "approve_", "commit_", "write_")
    for name, tool in catalog.AGENT_TOOLS.items():
        assert tool.gate is not None
        assert callable(tool.handler)
        assert not any(name.startswith(p) for p in write_ish)
