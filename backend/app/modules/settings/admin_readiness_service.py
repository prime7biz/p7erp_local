"""Admin go-live readiness + RBAC explain (Wave 1B). Read-only; admin-only callers."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChartOfAccount, Customer, Role, Tenant, User, Vendor


async def build_admin_readiness(db: AsyncSession, tenant: Tenant) -> dict[str, Any]:
    tid = tenant.id
    users = int(
        await db.scalar(select(func.count()).select_from(User).where(User.tenant_id == tid, User.is_active.is_(True)))
        or 0
    )
    roles = int(await db.scalar(select(func.count()).select_from(Role).where(Role.tenant_id == tid)) or 0)
    customers = int(
        await db.scalar(select(func.count()).select_from(Customer).where(Customer.tenant_id == tid)) or 0
    )
    vendors = int(await db.scalar(select(func.count()).select_from(Vendor).where(Vendor.tenant_id == tid)) or 0)
    accounts = int(
        await db.scalar(select(func.count()).select_from(ChartOfAccount).where(ChartOfAccount.tenant_id == tid))
        or 0
    )

    checks = [
        {
            "id": "active_users",
            "label": "Active users",
            "ok": users >= 1,
            "value": users,
            "hint": "Invite at least one active user besides the bootstrap admin.",
        },
        {
            "id": "roles",
            "label": "Roles configured",
            "ok": roles >= 1,
            "value": roles,
            "hint": "Keep admin / manager / operator roles with clear permissions.",
        },
        {
            "id": "customers",
            "label": "Customers on file",
            "ok": customers >= 1,
            "value": customers,
            "hint": "Add buyers before running sales or commercial documents.",
        },
        {
            "id": "vendors",
            "label": "Vendors on file",
            "ok": vendors >= 1,
            "value": vendors,
            "hint": "Add suppliers before purchase orders and GRNs.",
        },
        {
            "id": "chart_of_accounts",
            "label": "Chart of accounts",
            "ok": accounts >= 5,
            "value": accounts,
            "hint": "Import or seed a working chart before posting vouchers.",
        },
    ]
    passed = sum(1 for c in checks if c["ok"])
    return {
        "tenant_id": tid,
        "company_code": getattr(tenant, "company_code", None),
        "checks": checks,
        "passed": passed,
        "total": len(checks),
        "ready": passed == len(checks),
        "summary": (
            f"Go-live readiness: {passed}/{len(checks)} checks passed"
            f"{'' if passed == len(checks) else ' — finish the failing items before cutover'}."
        ),
        "source": "rules",
    }


def explain_rbac_role(role: Role) -> dict[str, Any]:
    """Plain-language summary of one role's permission map (no secrets)."""
    perms = role.permissions if isinstance(role.permissions, dict) else {}
    denied = sorted(k for k, v in perms.items() if v is False)
    granted = sorted(k for k, v in perms.items() if v is True)
    wild = [k for k in granted if k in ("*", "admin", "admin.*") or k.endswith(".*")]
    findings: list[str] = []
    if wild:
        findings.append(f"Broad grants: {', '.join(wild[:8])}.")
    if denied:
        findings.append(f"{len(denied)} explicit deny key(s) (missing key usually allows).")
    if not granted and not denied:
        findings.append("Empty permission map — missing keys are treated as allow for most modules.")
    summary = (
        f"Role {role.name}: {len(granted)} explicit allow(s), {len(denied)} explicit deny(s)."
    )
    return {
        "role_id": role.id,
        "role_name": role.name,
        "summary": summary,
        "findings": findings,
        "allow_count": len(granted),
        "deny_count": len(denied),
        "source": "rules",
    }
