"""Milestone 1 Phase 5: Free AI + storage caps; legacy tenants exempt."""

from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, UploadFile

from app.common.storage import FileStorageService
from app.config import get_settings
from app.modules.billing_catalog.guards import assert_free_ai_allowed, free_storage_cap_bytes, raise_storage_limit
from tests.freemium_fixtures import create_freemium_tenant, soft_delete_tenant


@pytest.mark.asyncio
async def test_free_ai_blocked_when_daily_limit_zero(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "freemium_free_daily_ai_limit", 0)
    ctx = await create_freemium_tenant()
    tenant_id = int(ctx["tenant_id"])
    try:
        from app.database import AsyncSessionLocal
        from app.models import Tenant

        async with AsyncSessionLocal() as db:
            tenant = await db.get(Tenant, tenant_id)
            assert tenant is not None
            with pytest.raises(HTTPException) as ei:
                assert_free_ai_allowed(tenant)
            assert ei.value.status_code == 403
            assert ei.value.detail["code"] == "PLAN_LIMIT_EXCEEDED"
            assert ei.value.detail["limit"] == "ai"
    finally:
        await soft_delete_tenant(tenant_id)


@pytest.mark.asyncio
async def test_legacy_tenant_ai_not_capped(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "freemium_free_daily_ai_limit", 0)
    tenant = SimpleNamespace(feature_flags={})  # no commercial_freemium_v1
    assert_free_ai_allowed(tenant)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_free_storage_cap_bytes_default():
    settings = get_settings()
    assert int(settings.freemium_free_max_storage_mb or 0) == 250
    ctx = await create_freemium_tenant()
    tenant_id = int(ctx["tenant_id"])
    try:
        from app.database import AsyncSessionLocal
        from app.models import Tenant

        async with AsyncSessionLocal() as db:
            tenant = await db.get(Tenant, tenant_id)
            assert tenant is not None
            cap = free_storage_cap_bytes(tenant)
            assert cap == 250 * 1024 * 1024
    finally:
        await soft_delete_tenant(tenant_id)


@pytest.mark.asyncio
async def test_storage_save_blocks_when_over_free_cap(monkeypatch, tmp_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "freemium_free_max_storage_mb", 1)  # 1 MB
    monkeypatch.setattr(settings, "media_root", str(tmp_path))

    ctx = await create_freemium_tenant()
    tenant_id = int(ctx["tenant_id"])
    try:
        from app.database import AsyncSessionLocal
        from app.models import Tenant
        from starlette.datastructures import Headers

        async with AsyncSessionLocal() as db:
            tenant = await db.get(Tenant, tenant_id)
            assert tenant is not None

            dest = tmp_path / str(tenant_id) / "style_pictures"
            dest.mkdir(parents=True)
            (dest / "pad.bin").write_bytes(b"x" * (900 * 1024))

            upload = UploadFile(
                filename="big.png",
                file=BytesIO(b"\x89PNG\r\n\x1a\n" + b"y" * (200 * 1024)),
                headers=Headers({"content-type": "image/png"}),
            )

            with pytest.raises(HTTPException) as ei:
                await FileStorageService.save_file(upload, tenant_id, "style_pictures", tenant=tenant)
            assert ei.value.status_code == 403
            assert ei.value.detail["code"] == "PLAN_LIMIT_EXCEEDED"
    finally:
        await soft_delete_tenant(tenant_id)


def test_raise_storage_limit_shape():
    with pytest.raises(HTTPException) as ei:
        raise_storage_limit()
    assert ei.value.status_code == 403
    assert ei.value.detail["code"] == "PLAN_LIMIT_EXCEEDED"
