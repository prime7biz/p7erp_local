from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authz import get_user_role_scoped_to_tenant
from app.common.permissions import HR_SETUP_BYPASS_ROLES
from app.models import Tenant, User

# AI permission matrix: use `app.modules.ai_tool.policy_eval.evaluate_ai_policy` /
# `evaluate_ai_safety_for_user` (kept out of this module to avoid import cycles).

_AI_ALLOWED_ROLES = {"admin", "manager", "owner", "super_admin", "superadmin", "analyst", "operator", "supervisor"}

# Tool keys under these prefixes need an explicit grant (no fallback to ai.read / ai.chat).
FAIL_CLOSED_TOOL_PREFIXES: tuple[str, ...] = ("ai.tools.finance.", "ai.tools.hr.", "ai.tools.payroll.")


def ensure_tenant_access(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")


def _permission_truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "allow", "enabled", "read", "write"}
    if isinstance(value, (int, float)):
        return value > 0
    if isinstance(value, dict):
        if "enabled" in value:
            return _permission_truthy(value.get("enabled"))
        if "read" in value:
            return _permission_truthy(value.get("read"))
    return False


async def get_role_name(db: AsyncSession, user: User) -> str:
    role = await get_user_role_scoped_to_tenant(db, user, user.tenant_id)
    return (role.name if role else "").strip().lower()


async def can_use_ai_module(db: AsyncSession, user: User) -> bool:
    role = await get_user_role_scoped_to_tenant(db, user, user.tenant_id)
    if not role:
        return False
    role_name = (role.name or "").strip().lower()
    if role_name in _AI_ALLOWED_ROLES:
        return True
    permissions = role.permissions or {}
    if _permission_truthy(permissions.get("ai.read")) or _permission_truthy(permissions.get("ai.chat")):
        return True
    # Class 1 / Super with ai module when authority classes are ON.
    from app.common.authority.policy import is_manager_equivalent_for_module
    from app.models import Tenant

    tenant = await db.get(Tenant, user.tenant_id)
    flags = tenant.feature_flags if tenant is not None else None
    return await is_manager_equivalent_for_module(db, user, user.tenant_id, "ai", feature_flags=flags)


def is_fail_closed_tool_key(permission_key: str) -> bool:
    """Finance/HR/payroll prefixes stay fail-closed; all ``*.write`` keys also need an explicit grant.

    Wave 3 MCP closeout: without this, ``ai.tools.merch.write`` / ``ai.tools.inventory.write``
    would fall through to ``ai.read`` / ``ai.chat`` and let read-only AI users call write tools.
    """
    key = (permission_key or "").strip()
    if not key:
        return False
    if any(key.startswith(prefix) for prefix in FAIL_CLOSED_TOOL_PREFIXES):
        return True
    return key.endswith(".write")


def _fail_closed_module_prefix(permission_key: str) -> str:
    """Derive ``ai.tools.<module>.`` from a key like ``ai.tools.merch.write`` (safe for any .write key)."""
    parts = (permission_key or "").split(".")
    if len(parts) >= 2:
        return ".".join(parts[:-1]) + "."
    return permission_key


def _fail_closed_granted(permissions: dict, permission_key: str) -> bool:
    if _permission_truthy(permissions.get(permission_key)):
        return True
    prefix = _fail_closed_module_prefix(permission_key)
    for wildcard in (f"{prefix}*", "ai.*", "*"):
        if permissions.get(wildcard) is True:
            return True
    return False


async def has_tool_permission(db: AsyncSession, user: User, permission_key: str) -> bool:
    role = await get_user_role_scoped_to_tenant(db, user, user.tenant_id)
    if not role:
        return False
    role_name = (role.name or "").strip().lower()
    if role_name in HR_SETUP_BYPASS_ROLES:
        return True
    from app.common.authority.policy import is_manager_equivalent_for_module
    from app.models import Tenant

    tenant = await db.get(Tenant, user.tenant_id)
    flags = tenant.feature_flags if tenant is not None else None
    if await is_manager_equivalent_for_module(db, user, user.tenant_id, "ai", feature_flags=flags):
        # Fail-closed finance/HR tools still need an explicit grant even for Class 1+ai.
        if not is_fail_closed_tool_key(permission_key):
            return True
    permissions = role.permissions if isinstance(role.permissions, dict) else {}
    if is_fail_closed_tool_key(permission_key):
        return _fail_closed_granted(permissions, permission_key)
    value = permissions.get(permission_key)
    if value is not None:
        return _permission_truthy(value)
    if isinstance(permissions.get("ai"), dict):
        ai_scope = permissions.get("ai") or {}
        if isinstance(ai_scope, dict):
            if permission_key.endswith(".read") and "read" in ai_scope:
                return _permission_truthy(ai_scope.get("read"))
    return _permission_truthy(permissions.get("ai.read")) or _permission_truthy(permissions.get("ai.chat"))


async def require_ai_access(db: AsyncSession, user: User) -> None:
    if not await can_use_ai_module(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No permission to use AI Tool")
