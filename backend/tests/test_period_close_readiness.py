"""Wave 1A: period-close readiness checklist (read-only)."""

from __future__ import annotations

from datetime import date

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import create_access_token
from app.database import get_db
from app.main import app
from app.models import AccountingPeriod, GoodsReceiving
from tests.go_live_fixtures import create_admin_tenant_with_user


def _auth(user, tenant) -> dict[str, str]:
    token = create_access_token(
        user.id, tenant_id=tenant.id, session_version=user.auth_session_version
    )
    return {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}


@pytest.mark.asyncio
async def test_period_close_readiness_blocks_on_open_grn_and_isolates_tenant(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    other, outsider, _ = await create_admin_tenant_with_user(db)

    period = AccountingPeriod(
        tenant_id=tenant.id,
        period_name="Mar-2026",
        start_date=date(2026, 3, 1),
        end_date=date(2026, 3, 31),
        is_closed=False,
    )
    db.add(period)
    await db.flush()
    db.add(
        GoodsReceiving(
            tenant_id=tenant.id,
            grn_code="GRN-READY-1",
            status="DRAFT",
            received_date=date(2026, 3, 10),
        )
    )
    await db.commit()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            ok = await ac.get(
                f"/api/v1/finance/accounting-periods/{period.id}/close-readiness",
                headers=_auth(user, tenant),
            )
            denied = await ac.get(
                f"/api/v1/finance/accounting-periods/{period.id}/close-readiness",
                headers=_auth(outsider, other) | {"X-Tenant-Id": str(tenant.id)},
            )
            missing = await ac.get(
                f"/api/v1/finance/accounting-periods/{period.id}/close-readiness",
                headers=_auth(outsider, other),
            )
    finally:
        app.dependency_overrides.clear()

    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["ready_to_close"] is False
    inv = next(i for i in body["items"] if i["code"] == "INVENTORY_BLOCKERS")
    assert inv["blocks_close"] is True
    assert inv["count"] >= 1
    assert denied.status_code in (401, 403)
    assert missing.status_code == 404
