"""Enterprise AI Phases 2-6: database-backed checks (tenant isolation, lifecycle, invoice, tools).

Run: docker compose exec backend pytest tests/test_ai_enterprise_phase2_6_db.py -q
"""

from __future__ import annotations

from datetime import datetime

import pytest

from app.models import AiUsageLog
from app.modules.ai_tool.agent.catalog import AGENT_TOOLS, AgentContext
from app.modules.ai_tool.billing.token_invoice import export_invoice
from app.modules.ai_tool.decision import lifecycle
from app.modules.ai_tool.decision.sec08 import MakerCheckerError
from app.modules.ai_tool.semantic.cache_outbox import bump_module_version, get_module_version
from tests.go_live_fixtures import create_admin_tenant_with_user


@pytest.mark.asyncio
async def test_outbox_bumps_are_per_tenant_and_module(db_session_integration):
    db = db_session_integration
    t1, _, _ = await create_admin_tenant_with_user(db)
    t2, _, _ = await create_admin_tenant_with_user(db)
    assert await get_module_version(db, t1.id, "inventory") == 0
    assert await bump_module_version(db, t1.id, "Inventory") == 1
    assert await bump_module_version(db, t1.id, "inventory") == 2
    assert await get_module_version(db, t1.id, "inventory") == 2
    assert await get_module_version(db, t1.id, "finance") == 0
    assert await get_module_version(db, t2.id, "inventory") == 0


@pytest.mark.asyncio
async def test_decision_case_flow_cross_tenant_and_maker_checker(db_session_integration):
    db = db_session_integration
    t1, u1, _ = await create_admin_tenant_with_user(db)
    t2, u2, _ = await create_admin_tenant_with_user(db)
    case = await lifecycle.create_case(db, tenant_id=t1.id, user_id=u1.id, title="Late fabric")
    for step in ("DIAGNOSED", "RECOMMENDED", "PROPOSED"):
        case = await lifecycle.transition_case(db, tenant_id=t1.id, case_id=case.id, actor_user_id=u1.id, target=step)
    assert case.status == "PROPOSED" and len(case.history_json) == 3

    # Another tenant cannot see or move it ("not found").
    assert await lifecycle.transition_case(db, tenant_id=t2.id, case_id=case.id, actor_user_id=u2.id, target="APPROVED") is None
    assert await lifecycle.list_cases(db, tenant_id=t2.id) == []

    # The proposer cannot approve; a different user can.
    with pytest.raises(MakerCheckerError):
        await lifecycle.transition_case(db, tenant_id=t1.id, case_id=case.id, actor_user_id=u1.id, target="APPROVED")
    approved = await lifecycle.transition_case(db, tenant_id=t1.id, case_id=case.id, actor_user_id=u1.id + 10_000, target="APPROVED")
    assert approved.status == "APPROVED"
    with pytest.raises(lifecycle.LifecycleError):
        await lifecycle.transition_case(db, tenant_id=t1.id, case_id=case.id, actor_user_id=u1.id, target="DETECTED")


@pytest.mark.asyncio
async def test_token_invoice_is_tenant_scoped(db_session_integration):
    db = db_session_integration
    t1, u1, _ = await create_admin_tenant_with_user(db)
    t2, _, _ = await create_admin_tenant_with_user(db)
    now = datetime(2026, 11, 10, 12, 0, 0)
    db.add_all(
        [
            AiUsageLog(tenant_id=t1.id, user_id=u1.id, provider="openrouter", feature="agent", total_tokens=100,
                       prompt_tokens=60, completion_tokens=40, estimated_cost_usd="0.01", created_at=now),
            AiUsageLog(tenant_id=t1.id, user_id=u1.id, provider="openrouter", feature="non_billable:agent", total_tokens=7,
                       estimated_cost_usd="0", created_at=now),
            AiUsageLog(tenant_id=t2.id, provider="openrouter", feature="agent", total_tokens=999, created_at=now),
            AiUsageLog(tenant_id=t1.id, provider="openrouter", feature="agent", total_tokens=5, created_at=datetime(2026, 10, 31)),
        ]
    )
    await db.flush()
    inv = await export_invoice(db, t1.id, 2026, 11)
    assert inv["totals"]["billable"]["total_tokens"] == 100
    assert inv["totals"]["non_billable"]["total_tokens"] == 7
    assert inv["reconciled"] is True


@pytest.mark.asyncio
async def test_analytical_query_tool_end_to_end_with_cache_flag(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        "ai_analytical_query_v1": True,
        "ai_diagnostic_advisor_v1": True,
    }
    await db.flush()
    ctx = AgentContext(db=db, tenant=tenant, user=user, session_id=0, message_id=None, request_id="t")
    out = await AGENT_TOOLS["run_analytical_query"].handler(ctx, {"metric_id": "open_orders", "period": "this_month"})
    assert out.get("blocked") is not True, out
    assert out["data"]["metric_id"] == "open_orders" and out["data"]["cache_hit"] is False
    assert out["data"]["date_from"] and "diagnostics" in out["data"]

    unknown = await AGENT_TOOLS["run_analytical_query"].handler(ctx, {"metric_id": "does_not_exist"})
    assert unknown["blocked"] is True
