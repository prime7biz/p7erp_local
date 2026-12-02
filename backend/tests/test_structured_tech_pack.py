"""Structured Tech Pack MVP (flag structured_tech_pack_v1).

Run: docker compose exec backend pytest tests/test_structured_tech_pack.py -q
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import get_current_user
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import STRUCTURED_TECH_PACK_V1
from app.database import get_db
from app.main import app
from tests.merch_fixtures import (
    create_customer,
    create_garment_style,
    create_merch_tenant_with_user,
)


def _override(app_obj, db, user, tenant):
    async def override_db():
        yield db

    async def override_user():
        return user

    async def override_tenant():
        return tenant

    app_obj.dependency_overrides[get_db] = override_db
    app_obj.dependency_overrides[get_current_user] = override_user
    app_obj.dependency_overrides[require_tenant] = override_tenant


def _clear(app_obj):
    app_obj.dependency_overrides.pop(get_db, None)
    app_obj.dependency_overrides.pop(get_current_user, None)
    app_obj.dependency_overrides.pop(require_tenant, None)


@pytest.mark.asyncio
async def test_tech_pack_flag_off_returns_409(db_session_integration):
    db = db_session_integration
    t, u, _ = await create_merch_tenant_with_user(db)
    c = await create_customer(db, t)
    s = await create_garment_style(db, t, c)
    await db.commit()

    _override(app, db, u, t)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                "/api/v1/merch/tech-packs",
                headers={"X-Tenant-Id": str(t.id)},
                json={"style_id": s.id, "title": "Pack A"},
            )
        assert r.status_code == 409, r.text
        body = r.json()
        detail = body.get("detail") or {}
        assert (detail.get("code") if isinstance(detail, dict) else None) == "STRUCTURED_TECH_PACK_FLAG_OFF"
    finally:
        _clear(app)


@pytest.mark.asyncio
async def test_tech_pack_crud_and_cross_tenant_404(db_session_integration):
    db = db_session_integration
    t, u, _ = await create_merch_tenant_with_user(db)
    t.feature_flags = {**(t.feature_flags or {}), STRUCTURED_TECH_PACK_V1: True}
    c = await create_customer(db, t)
    s = await create_garment_style(db, t, c)
    t_b, u_b, _ = await create_merch_tenant_with_user(db)
    t_b.feature_flags = {**(t_b.feature_flags or {}), STRUCTURED_TECH_PACK_V1: True}
    await db.commit()

    _override(app, db, u, t)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                "/api/v1/merch/tech-packs",
                headers={"X-Tenant-Id": str(t.id)},
                json={
                    "style_id": s.id,
                    "title": "Summer Tee Pack",
                    "measurements": [
                        {"pom_code": "CB", "pom_name": "Chest", "size_label": "M", "value_cm": "52.0"}
                    ],
                    "construction_notes": [{"section": "SEAMS", "body": "4-thread overlock"}],
                },
            )
            assert r.status_code == 201, r.text
            pack = r.json()
            pack_id = pack["id"]
            assert pack["version_no"] == 1
            assert len(pack["measurements"]) == 1

            r2 = await ac.get(
                f"/api/v1/merch/tech-packs/{pack_id}",
                headers={"X-Tenant-Id": str(t.id)},
            )
            assert r2.status_code == 200, r2.text

            pdf = await ac.get(
                f"/api/v1/merch/tech-packs/{pack_id}/export.pdf",
                headers={"X-Tenant-Id": str(t.id)},
            )
            assert pdf.status_code == 200, pdf.text
            assert pdf.headers.get("content-type", "").startswith("application/pdf")
            assert pdf.content[:4] == b"%PDF"
    finally:
        _clear(app)

    _override(app, db, u_b, t_b)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.get(
                f"/api/v1/merch/tech-packs/{pack_id}",
                headers={"X-Tenant-Id": str(t_b.id)},
            )
        assert r.status_code == 404, r.text
    finally:
        _clear(app)


@pytest.mark.asyncio
async def test_tech_pack_rejects_foreign_style(db_session_integration):
    db = db_session_integration
    t, u, _ = await create_merch_tenant_with_user(db)
    t.feature_flags = {**(t.feature_flags or {}), STRUCTURED_TECH_PACK_V1: True}
    t_b, _, _ = await create_merch_tenant_with_user(db)
    c_b = await create_customer(db, t_b)
    s_b = await create_garment_style(db, t_b, c_b)
    await db.commit()

    _override(app, db, u, t)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                "/api/v1/merch/tech-packs",
                headers={"X-Tenant-Id": str(t.id)},
                json={"style_id": s_b.id, "title": "Steal"},
            )
        assert r.status_code == 404, r.text
    finally:
        _clear(app)
