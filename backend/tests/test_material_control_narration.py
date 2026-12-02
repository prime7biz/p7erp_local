"""Wave 1B: Material Control action-queue + soft 3-way narration (rules-only).

Run: docker compose exec -T backend pytest tests/test_material_control_narration.py -q
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import get_current_user
from app.common.tenant import require_tenant
from app.database import get_db
from app.main import app
from app.modules.material_control.narration_service import narrate_action_queue
from app.modules.material_control.schemas import ActionQueueItem, ActionQueueResponse

from tests.go_live_fixtures import seed_inventory_chain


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


def test_narrate_action_queue_empty():
    out = narrate_action_queue(ActionQueueResponse(items=[], truncated=False))
    assert out.source == "rules"
    assert "Nothing waiting" in out.summary
    assert out.findings == []


def test_narrate_action_queue_counts_kinds():
    items = [
        ActionQueueItem(
            kind="GRN_DRAFT",
            severity="urgent",
            title="Draft GRN A",
            detail="Open draft",
            href="/app/inventory/grn/1",
            record_id=1,
            record_code="GRN-1",
            as_of_date=date(2026, 5, 1),
        ),
        ActionQueueItem(
            kind="GRN_UNBILLED",
            severity="warn",
            title="Unbilled GRN B",
            href="/app/inventory/grn/2",
            record_id=2,
            record_code="GRN-2",
        ),
        ActionQueueItem(
            kind="GRN_DRAFT",
            severity="info",
            title="Draft GRN C",
            href="/app/inventory/grn/3",
            record_id=3,
        ),
    ]
    out = narrate_action_queue(ActionQueueResponse(items=items, truncated=False))
    assert out.source == "rules"
    assert "3 action" in out.summary
    assert any("urgent" in f for f in out.findings)
    assert any("draft GRN" in f for f in out.findings)
    assert any("unbilled" in f for f in out.findings)


@pytest.mark.asyncio
async def test_actions_includes_narration_when_hub_on(db_session_integration):
    db = db_session_integration
    tenant, user, _wh, _vendor, _item = await seed_inventory_chain(db)
    flags = dict(tenant.feature_flags or {})
    flags["material_control_hub_v1"] = True
    tenant.feature_flags = flags
    await db.commit()
    try:
        async with await _api_client(db, tenant, user) as ac:
            res = await ac.get("/api/v1/material-control/actions")
            assert res.status_code == 200, res.text
            body = res.json()
            assert "items" in body
            narr = body.get("narration")
            assert narr is not None
            assert narr.get("source") == "rules"
            assert isinstance(narr.get("summary"), str)
            assert isinstance(narr.get("findings"), list)
    finally:
        _clear()


@pytest.mark.asyncio
async def test_three_way_narration_flag_off_404(db_session_integration):
    db = db_session_integration
    tenant, user, _wh, _vendor, _item = await seed_inventory_chain(db)
    flags = dict(tenant.feature_flags or {})
    flags.pop("material_control_hub_v1", None)
    flags.pop("material_inbound_v2", None)
    tenant.feature_flags = flags
    await db.commit()
    try:
        async with await _api_client(db, tenant, user) as ac:
            res = await ac.get("/api/v1/material-control/three-way-match/narration")
            assert res.status_code == 404, res.text
    finally:
        _clear()


@pytest.mark.asyncio
async def test_three_way_narration_when_hub_on(db_session_integration):
    db = db_session_integration
    tenant, user, _wh, _vendor, _item = await seed_inventory_chain(db)
    flags = dict(tenant.feature_flags or {})
    flags["material_control_hub_v1"] = True
    tenant.feature_flags = flags
    await db.commit()
    try:
        async with await _api_client(db, tenant, user) as ac:
            res = await ac.get("/api/v1/material-control/three-way-match/narration")
            assert res.status_code == 200, res.text
            body = res.json()
            assert body.get("source") == "rules"
            assert body.get("warn_only") is True
            assert isinstance(body.get("summary"), str)
            assert isinstance(body.get("findings"), list)
            assert "exception_count" in body
    finally:
        _clear()
