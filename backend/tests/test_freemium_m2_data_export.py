"""Milestone 2: tenant data export ZIP + offboarding requests.

Run:
    docker compose exec backend pytest tests/test_freemium_m2_data_export.py -q
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.common.auth import create_access_token, hash_password
from app.common.storage import get_media_root
from app.config import get_settings
from app.database import get_db
from app.main import app
from app.models import AuditLog, Role, Tenant, TenantDataExportJob, TenantOffboardingRequest, User, Vendor
from app.modules.tenant_data_export import service as export_service
from app.modules.tenant_data_export.runner import process_export_job
from tests.freemium_m2_fixtures import auth_headers, make_tenant

PWD = "TestPass123!"


@pytest.fixture
def client_db(db_session_integration, monkeypatch):
    async def override_db():
        yield db_session_integration

    # Never touch the real queue from tests.
    from app.workers import data_export_worker

    monkeypatch.setattr(data_export_worker.build_tenant_export_task, "delay", lambda *_a, **_k: None)
    app.dependency_overrides[get_db] = override_db
    created: list[str] = []
    try:
        yield db_session_integration, created
    finally:
        app.dependency_overrides.pop(get_db, None)
        for p in created:
            try:
                (get_media_root() / p).unlink(missing_ok=True)
            except OSError:
                pass


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def test_denylist_and_csv_escape_helpers():
    for bad in (
        "password_hash",
        "totp_secret",
        "token_hash",
        "api_key_hash",
        "reset_token",
        "secret",
        "attendance_device_pin",
        "device_pin",
    ):
        assert export_service.is_denied_column(bad)
    assert not export_service.is_denied_column("name")
    assert not export_service.is_denied_column("employee_code")
    assert export_service.safe_csv_cell("=1+1") == "'=1+1"
    assert export_service.safe_csv_cell("@SUM(A1)") == "'@SUM(A1)"
    assert export_service.safe_csv_cell("+cmd") == "'+cmd"
    assert export_service.safe_csv_cell("-2+3") == "'-2+3"
    assert export_service.safe_csv_cell("Acme") == "Acme"
    assert export_service.safe_csv_cell(None) == ""


def test_export_path_containment_rejects_prefix_sibling(tmp_path):
    """startswith would allow tenant_exports_evil; is_relative_to must not."""
    from pathlib import Path

    root = tmp_path / "media"
    tenant_dir = root / "7" / "tenant_exports"
    tenant_dir.mkdir(parents=True)
    good = tenant_dir / "abc.zip"
    good.write_bytes(b"ok")
    evil_dir = root / "7" / "tenant_exports_evil"
    evil_dir.mkdir()
    evil = evil_dir / "steal.zip"
    evil.write_bytes(b"no")
    assert export_service.path_inside_dir(good, tenant_dir)
    assert not export_service.path_inside_dir(evil, tenant_dir)
    assert Path(evil).resolve().parent != tenant_dir.resolve()


@pytest.mark.asyncio
async def test_export_requires_password_and_admin(client_db):
    db, _ = client_db
    a = await make_tenant(db)
    await db.commit()
    async with _client() as ac:
        bad = await ac.post("/api/v1/settings/data-exports", json={"password": "wrong"}, headers=auth_headers(a))
        assert bad.status_code == 403
        assert (await db.execute(select(TenantDataExportJob).where(TenantDataExportJob.tenant_id == a["tenant"].id))).first() is None


@pytest.mark.asyncio
async def test_export_build_download_denylist_and_audit(client_db):
    db, created = client_db
    a = await make_tenant(db)
    tenant = a["tenant"]
    db.add(Vendor(tenant_id=tenant.id, vendor_code=f"V{a['suffix']}", name="=HYPERLINK(\"http://x\")"))
    await db.commit()
    headers = auth_headers(a)
    async with _client() as ac:
        r = await ac.post("/api/v1/settings/data-exports", json={"password": PWD}, headers=headers)
        assert r.status_code == 202, r.text
        job_id = r.json()["id"]
        assert r.json()["status"] == "pending"

        # Not ready yet -> cannot download
        early = await ac.get(f"/api/v1/settings/data-exports/{job_id}/download", headers=headers)
        assert early.status_code == 409

        assert await process_export_job(db, job_id) == "ready"
        job = await db.get(TenantDataExportJob, job_id)
        created.append(job.storage_path)
        assert job.storage_path and str(tenant.id) in job.storage_path
        assert job.expires_at is not None

        dl = await ac.get(f"/api/v1/settings/data-exports/{job_id}/download", headers=headers)
        assert dl.status_code == 200
        assert dl.headers["content-type"] == "application/zip"
        zf = zipfile.ZipFile(io.BytesIO(dl.content))
        names = set(zf.namelist())
        assert {"manifest.json", "vendors.csv", "customers.csv", "orders.csv", "vouchers.csv", "stock_summary.csv"} <= names
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["tenant_id"] == tenant.id
        assert "hr_employees" in manifest["skipped"]  # requester lacks HR keys

        vendors_csv = zf.read("vendors.csv").decode("utf-8-sig")
        assert "'=HYPERLINK" in vendors_csv  # formula neutralised
        assert f"V{a['suffix']}" in vendors_csv

        # Denylist: no secret-looking column in any file, no HR file
        blob = b"".join(zf.read(n) for n in names).lower()
        first_lines = [zf.read(n).decode("utf-8-sig").splitlines()[0].lower() for n in names if n.endswith(".csv")]
        for line in first_lines:
            for word in ("password", "totp", "secret", "token", "api_key", "hash"):
                assert word not in line, (word, line)
        assert b"hr_employees" not in "".join(names).encode()
        assert b"password_hash" not in blob

        audits = {
            x.action
            for x in (await db.execute(select(AuditLog).where(AuditLog.tenant_id == tenant.id))).scalars().all()
        }
        assert {"TENANT_DATA_EXPORT_REQUESTED", "TENANT_DATA_EXPORT_DOWNLOADED"} <= audits


@pytest.mark.asyncio
async def test_hr_data_only_with_hr_permission(client_db):
    db, created = client_db
    a = await make_tenant(db, role_permissions={"hr.payroll.manage": True})
    await db.commit()
    headers = auth_headers(a)
    async with _client() as ac:
        r = await ac.post("/api/v1/settings/data-exports", json={"password": PWD}, headers=headers)
        assert r.status_code == 202
        job_id = r.json()["id"]
        assert r.json()["include_hr_sensitive"] is True
        assert await process_export_job(db, job_id) == "ready"
        job = await db.get(TenantDataExportJob, job_id)
        created.append(job.storage_path)
        dl = await ac.get(f"/api/v1/settings/data-exports/{job_id}/download", headers=headers)
        zf = zipfile.ZipFile(io.BytesIO(dl.content))
        header = zf.read("hr_employees.csv").decode("utf-8-sig").splitlines()[0]
        assert "bank_account_number" in header  # payroll key granted
        assert "national_id" not in header  # identity key NOT granted


@pytest.mark.asyncio
async def test_export_cross_tenant_404(client_db):
    db, created = client_db
    a = await make_tenant(db)
    b = await make_tenant(db)
    await db.commit()
    async with _client() as ac:
        r = await ac.post("/api/v1/settings/data-exports", json={"password": PWD}, headers=auth_headers(a))
        job_id = r.json()["id"]
        assert await process_export_job(db, job_id) == "ready"
        created.append((await db.get(TenantDataExportJob, job_id)).storage_path)
        assert (await ac.get(f"/api/v1/settings/data-exports/{job_id}", headers=auth_headers(b))).status_code == 404
        assert (await ac.get(f"/api/v1/settings/data-exports/{job_id}/download", headers=auth_headers(b))).status_code == 404
        listing = await ac.get("/api/v1/settings/data-exports", headers=auth_headers(b))
        assert listing.json()["items"] == []


@pytest.mark.asyncio
async def test_export_rate_limits(client_db, monkeypatch):
    db, _ = client_db
    monkeypatch.setattr(get_settings(), "freemium_data_export_max_per_day", 2)
    a = await make_tenant(db)
    await db.commit()
    headers = auth_headers(a)
    async with _client() as ac:
        first = await ac.post("/api/v1/settings/data-exports", json={"password": PWD}, headers=headers)
        assert first.status_code == 202
        # one active job at a time
        blocked = await ac.post("/api/v1/settings/data-exports", json={"password": PWD}, headers=headers)
        assert blocked.status_code == 429

        job = await db.get(TenantDataExportJob, first.json()["id"])
        job.status = "failed"
        await db.commit()
        second = await ac.post("/api/v1/settings/data-exports", json={"password": PWD}, headers=headers)
        assert second.status_code == 202
        (await db.get(TenantDataExportJob, second.json()["id"])).status = "failed"
        await db.commit()
        # daily cap (2) reached
        third = await ac.post("/api/v1/settings/data-exports", json={"password": PWD}, headers=headers)
        assert third.status_code == 429


@pytest.mark.asyncio
async def test_offboarding_validation_owner_only_and_never_deletes(client_db):
    db, _ = client_db
    a = await make_tenant(db)
    tenant = a["tenant"]
    other_admin = User(
        tenant_id=tenant.id,
        role_id=a["role"].id,
        email=f"adm2-{a['suffix']}@example.com",
        password_hash=await hash_password(PWD),
        is_active=True,
        is_tenant_super_admin=False,
    )
    db.add(other_admin)
    await db.flush()
    await db.commit()
    owner_headers = auth_headers(a)
    token = create_access_token(other_admin.id, tenant_id=tenant.id, session_version=other_admin.auth_session_version)
    admin_headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}
    url = "/api/v1/settings/offboarding-requests"
    good = {"password": PWD, "company_code": tenant.company_code}
    async with _client() as ac:
        assert (await ac.post(url, json=good, headers=admin_headers)).status_code == 403  # not the owner
        assert (await ac.post(url, json={**good, "password": "nope"}, headers=owner_headers)).status_code == 403
        assert (await ac.post(url, json={**good, "company_code": "WRONG"}, headers=owner_headers)).status_code == 400
        assert (await db.execute(select(TenantOffboardingRequest).where(TenantOffboardingRequest.tenant_id == tenant.id))).first() is None

        ok = await ac.post(url, json={**good, "company_code": tenant.company_code.lower(), "reason": "closing"}, headers=owner_headers)
        assert ok.status_code == 201, ok.text
        assert ok.json()["status"] == "pending"
        again = await ac.post(url, json=good, headers=owner_headers)
        assert again.json()["already_requested"] is True
        assert again.json()["id"] == ok.json()["id"]

    await db.refresh(tenant)
    assert tenant.is_active is True and tenant.deleted_at is None  # nothing is deleted
    actions = {
        x.action for x in (await db.execute(select(AuditLog).where(AuditLog.tenant_id == tenant.id))).scalars().all()
    }
    assert "TENANT_OFFBOARDING_REQUESTED" in actions


@pytest.mark.asyncio
async def test_admin_offboarding_review_never_deletes(client_db):
    """PATCH review only records a decision — tenant + business rows stay."""
    import uuid
    from datetime import datetime, timedelta

    from app.models import AdminSession, PlatformAdmin
    from app.modules.admin.auth import create_admin_access_token

    db, _ = client_db
    ctx = await make_tenant(db)
    tenant = ctx["tenant"]
    vendor = Vendor(
        tenant_id=tenant.id,
        name=f"Keep Me {ctx['suffix']}",
        vendor_code=f"V-{ctx['suffix']}"[:20],
    )
    db.add(vendor)
    await db.flush()
    req = TenantOffboardingRequest(
        tenant_id=tenant.id,
        requested_by_user_id=ctx["owner"].id,
        status="pending",
        confirmation_company_code=tenant.company_code or "X",
        reason="review test",
    )
    db.add(req)
    slug = uuid.uuid4().hex[:10]
    pa = PlatformAdmin(
        username=f"pa_{slug}",
        email=f"pa_{slug}@example.com",
        password_hash=await hash_password(PWD),
        role="super_admin",
        is_active=True,
    )
    db.add(pa)
    await db.flush()
    sess = AdminSession(admin_id=pa.id, token_hash=slug, expires_at=datetime.utcnow() + timedelta(hours=1))
    db.add(sess)
    await db.flush()
    await db.commit()
    admin_headers = {"Authorization": f"Bearer {create_admin_access_token(admin_id=pa.id, session_id=sess.id)}"}
    vendor_id = vendor.id
    req_id = req.id

    async with _client() as ac:
        listed = await ac.get("/api/v1/admin/offboarding-requests?status=pending", headers=admin_headers)
        assert listed.status_code == 200, listed.text
        assert any(i["id"] == req_id for i in listed.json()["items"])

        reviewed = await ac.patch(
            f"/api/v1/admin/offboarding-requests/{req_id}",
            json={"status": "approved", "admin_notes": "backup confirmed; no wipe"},
            headers=admin_headers,
        )
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()["status"] == "approved"

    await db.refresh(tenant)
    assert tenant.is_active is True and tenant.deleted_at is None
    still = await db.get(Vendor, vendor_id)
    assert still is not None and still.tenant_id == tenant.id
    await db.refresh(req)
    assert req.status == "approved" and req.reviewed_at is not None
    # Platform admin audit is separate; request must not have triggered tenant soft-delete.
