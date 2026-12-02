from datetime import datetime
from functools import lru_cache
import logging
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination import MAX_PAGE_SIZE
from app.common.auth import create_access_token, get_current_user, hash_password
from app.common.email_service import send_staff_welcome_email
from app.common.plan_enforcer import assert_can_add_user
from app.common.permissions import (
    internal_permission_granted,
    permissions_registry_api_payload,
    require_internal_permission,
)
from app.common.username import generate_unique_username_for_tenant
from app.common.authz import ensure_user_is_tenant_admin
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import (
    HR_BD_SALARY_TDS_ENABLED,
    MANPOWER_FLOOR_SUGGESTED_V1,
    MANPOWER_QUOTA_ENFORCEMENT_V1,
    MANPOWER_SMV_PANEL_V1,
    MFG_ADVANCED_PLANNING_V1,
    MFG_COST_INTELLIGENCE_V1,
    MFG_FINANCIAL_READINESS_V1,
    MFG_INTEGRATED_PLANNING_V1,
    MFG_MATERIAL_ALLOCATION_V1,
    MFG_PLAN_FOUR_EYES,
    MFG_PREDICTIVE_AI_TEXT_V1,
    MFG_PREDICTIVE_INTELLIGENCE_V1,
    RBAC_MODE_ENFORCE,
    get_tenant_rbac_mode,
    is_manufacturing_intelligence_v1_enabled,
    is_manpower_control_v1_enabled,
    is_manpower_floor_suggested_v1_enabled,
    is_manpower_quota_enforcement_v1_enabled,
    is_manpower_smv_panel_v1_enabled,
    is_mfg_advanced_planning_v1_enabled,
    is_mfg_cost_intelligence_v1_enabled,
    is_mfg_financial_readiness_v1_enabled,
    is_mfg_integrated_planning_v1_enabled,
    is_mfg_material_allocation_v1_enabled,
    is_mfg_plan_four_eyes_enabled,
    is_mfg_predictive_ai_text_v1_enabled,
    is_mfg_predictive_intelligence_v1_enabled,
    is_hr_employee_change_approval_enabled,
    is_hr_month_end_attendance_override_v1_enabled,
    is_payroll_four_eyes_enabled,
    is_single_session_enforced,
    is_user_authority_classes_v1_enabled,
    normalize_feature_flags,
    with_effective_default_flags,
)
from app.common.authority.policy import (
    assert_super_admin_protected,
    load_user_module_codes,
    preflight_authority_activation,
)
from app.common.authority.user_admin import (
    apply_authority_on_create,
    apply_authority_on_update,
    load_linked_employee_info,
    resolve_role_for_authority_class,
    search_linkable_employees,
)
from app.modules.hr.employee_identity import EMPLOYEE_NUMBER_FORMAT_KEY
from app.modules.hr_localization.enforcement_flags import ENFORCEMENT_FLAGS
from app.modules.hr_localization.preset_service import PRESET_MARKER_KEY

HR_BD_MANAGED_FLAG_KEYS: tuple[str, ...] = (
    *ENFORCEMENT_FLAGS,
    PRESET_MARKER_KEY,
    EMPLOYEE_NUMBER_FORMAT_KEY,
    HR_BD_SALARY_TDS_ENABLED,
)
from app.database import get_db
from app.models import AuditLog, BackupJob, CommissionMode, Role, Tenant, User
from app.modules.audit.query import list_tenant_audit_logs
from app.modules.audit.service import log_action
from app.modules.auth.session_query import list_login_sessions
from app.modules.auth.session_service import (
    ENDED_SIGNED_OUT_BY_USER,
    close_open_sessions,
    create_login_session,
    new_session_id,
    session_tracking_enabled,
)
from app.modules.settings import backup_status
from app.external_access.admin.router import router as external_access_admin_router
from app.modules.staff_invite.router import router as staff_invite_router
from app.modules.tenant_data_export.router import router as tenant_data_export_router
from app.modules.billing_catalog.tenant_invoice_router import router as tenant_invoice_router
from app.modules.settings.schemas import (
    BackupHistoryRow,
    BackupStatusResponse,
    SettingsAuditLogListResponse,
    SignOutOtherSessionsResponse,
    UserLoginSessionListResponse,
    SettingsChequeTemplatesListResponse,
    SettingsChequeTemplateRow,
    SettingsConfigResponse,
    SettingsConfigUpdate,
    SettingsPricingResponse,
    SettingsRoleCreate,
    SettingsRoleResponse,
    SettingsRoleUpdate,
    LinkableEmployeeRow,
    SettingsUserCreate,
    SettingsUserResponse,
    SettingsUserUpdate,
)

logger = logging.getLogger(__name__)


async def _settings_user_response(db, tenant_id: int, u: User, role: Role) -> SettingsUserResponse:
    modules = sorted(await load_user_module_codes(db, tenant_id=tenant_id, user_id=u.id))
    emp_id, emp_desig, emp_label = await load_linked_employee_info(db, tenant_id=tenant_id, user_id=u.id)
    return SettingsUserResponse(
        id=u.id,
        tenant_id=u.tenant_id,
        role_id=u.role_id,
        email=u.email,
        username=u.username,
        first_name=u.first_name,
        last_name=u.last_name,
        is_active=u.is_active,
        role_name=role.display_name,
        designation=u.designation or emp_desig,
        authority_class=u.authority_class,
        is_tenant_super_admin=bool(getattr(u, "is_tenant_super_admin", False)),
        module_grants=modules,
        employee_id=emp_id,
        employee_label=emp_label,
    )


router = APIRouter(
    prefix="/settings",
    tags=["settings"],
    dependencies=[Depends(require_internal_permission("settings.access"))],
)
router.include_router(external_access_admin_router)
router.include_router(staff_invite_router)
router.include_router(tenant_data_export_router)
router.include_router(tenant_invoice_router)


def _ensure_user_tenant(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")


def _is_protected_role(role: Role) -> bool:
    return bool(getattr(role, "is_system", False))


async def _get_tenant_role(db: AsyncSession, tenant_id: int, role_id: int) -> Role:
    result = await db.execute(select(Role).where(Role.id == role_id, Role.tenant_id == tenant_id))
    role = result.scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Role not found")
    return role


PAYROLL_APPROVER_ROLE_NAMES = ("admin", "manager", "super_admin", "superadmin", "owner")


async def _count_payroll_approvers(db: AsyncSession, tenant_id: int) -> int:
    """Active users whose role may approve payroll runs (same role names as hr_payroll)."""
    return int(
        (
            await db.execute(
                select(func.count(User.id))
                .join(Role, Role.id == User.role_id)
                .where(
                    User.tenant_id == tenant_id,
                    # Same role scope as get_user_role_scoped_to_tenant (tenant role or shared global role).
                    or_(Role.tenant_id == tenant_id, Role.tenant_id.is_(None)),
                    User.is_active.is_(True),
                    func.lower(func.trim(Role.name)).in_(PAYROLL_APPROVER_ROLE_NAMES),
                )
            )
        ).scalar_one()
        or 0
    )


async def _employee_change_tier_holders(db: AsyncSession, tenant_id: int) -> tuple[set[int], set[int]]:
    """Active users whose role explicitly grants the Tier 1 / Tier 2 employee-change keys."""
    from app.common.permissions import (
        PERMISSION_HR_EMPLOYEE_CHANGE_TIER1,
        PERMISSION_HR_EMPLOYEE_CHANGE_TIER2,
        explicit_permission_granted,
    )

    rows = (
        await db.execute(
            select(User.id, Role)
            .join(Role, Role.id == User.role_id)
            .where(
                User.tenant_id == tenant_id,
                or_(Role.tenant_id == tenant_id, Role.tenant_id.is_(None)),
                User.is_active.is_(True),
            )
        )
    ).all()
    tier1 = {uid for uid, role in rows if explicit_permission_granted(role=role, permission_key=PERMISSION_HR_EMPLOYEE_CHANGE_TIER1)}
    tier2 = {uid for uid, role in rows if explicit_permission_granted(role=role, permission_key=PERMISSION_HR_EMPLOYEE_CHANGE_TIER2)}
    return tier1, tier2


PLAN_APPROVER_ROLE_NAMES = ("admin", "manager")
_MFG_PLAN_APPROVE_KEY = "production.planning.approve"
_MFG_PLAN_ENDPOINT_KEYS = ("production.planning.read", _MFG_PLAN_APPROVE_KEY)
_MAX_APPROVER_SCAN = 5000


async def _count_plan_approvers(db: AsyncSession, tenant_id: int, *, rbac_enforced: bool = False) -> int:
    """Active users who can approve plan revisions.

    RBAC off / shadow: admin / manager role, or production.planning.approve granted. RBAC enforce: only users the
    approve endpoint lets through (production.planning.read AND .approve granted; managers get no bypass there).
    """
    rows = (
        await db.execute(
            select(Role.name, Role.permissions)
            .join(User, User.role_id == Role.id)
            .where(
                User.tenant_id == tenant_id,
                or_(Role.tenant_id == tenant_id, Role.tenant_id.is_(None)),
                User.is_active.is_(True),
            )
            .limit(_MAX_APPROVER_SCAN)
        )
    ).all()
    count = 0
    for name, permissions in rows:
        role = SimpleNamespace(name=name, permissions=permissions)
        if rbac_enforced:
            if all(internal_permission_granted(role=role, permission_key=k) for k in _MFG_PLAN_ENDPOINT_KEYS):
                count += 1
        elif (name or "").strip().lower() in PLAN_APPROVER_ROLE_NAMES or internal_permission_granted(
            role=role, permission_key=_MFG_PLAN_APPROVE_KEY
        ):
            count += 1
    return count


_MFG_GUARDED = (
    (MFG_MATERIAL_ALLOCATION_V1, is_mfg_material_allocation_v1_enabled),
    (MFG_INTEGRATED_PLANNING_V1, is_mfg_integrated_planning_v1_enabled),
    (MFG_PLAN_FOUR_EYES, is_mfg_plan_four_eyes_enabled),
    # Phase 3 (cost at completion, cash requirement): also need manufacturing_intelligence_v1.
    (MFG_COST_INTELLIGENCE_V1, is_mfg_cost_intelligence_v1_enabled),
    (MFG_FINANCIAL_READINESS_V1, is_mfg_financial_readiness_v1_enabled),
    # Phase 4 (predictive): need manufacturing_intelligence_v1; the AI text switch also needs the predictive switch.
    (MFG_PREDICTIVE_INTELLIGENCE_V1, is_mfg_predictive_intelligence_v1_enabled),
    (MFG_PREDICTIVE_AI_TEXT_V1, is_mfg_predictive_ai_text_v1_enabled),
    # Phase 5 (forward plan, scenarios): needs manufacturing_intelligence_v1.
    (MFG_ADVANCED_PLANNING_V1, is_mfg_advanced_planning_v1_enabled),
)


def _predictive_effective(flags: dict) -> bool:
    return is_manufacturing_intelligence_v1_enabled(flags) and is_mfg_predictive_intelligence_v1_enabled(flags)


async def _check_mfg_planning_flags(db: AsyncSession, tenant_id: int, current: dict, new_flags: dict) -> list[str]:
    """Manufacturing Intelligence Phase 2 switches (plan section 15 #17). Returns the changes to audit.

    Allocation / integrated planning / Phase 3 cost intelligence and financial readiness can be switched on only
    while manufacturing_intelligence_v1 is on; plan
    four-eyes only with at least 2 active users who can approve plans. Switching off is always allowed.
    """
    changes: list[str] = []
    mi_on = is_manufacturing_intelligence_v1_enabled(new_flags)
    for key, enabled in _MFG_GUARDED:
        was, now = enabled(current), enabled(new_flags)
        if now and not was:
            if key != MFG_PLAN_FOUR_EYES and not mi_on:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"{key} can be switched on only while manufacturing_intelligence_v1 is on.",
                )
            if key == MFG_PREDICTIVE_AI_TEXT_V1 and not is_mfg_predictive_intelligence_v1_enabled(new_flags):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"{key} can be switched on only while {MFG_PREDICTIVE_INTELLIGENCE_V1} is on.",
                )
            rbac_enforced = get_tenant_rbac_mode(new_flags) == RBAC_MODE_ENFORCE
            if key == MFG_PLAN_FOUR_EYES and await _count_plan_approvers(db, tenant_id, rbac_enforced=rbac_enforced) < 2:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Plan four-eyes approval needs at least 2 active users who can approve plans (admin or "
                        "manager role, or production.planning.approve); otherwise nobody could approve a plan change."
                    ),
                )
        if now != was:
            changes.append(f"{key} {'enabled' if now else 'disabled'}")
    return changes


_MANPOWER_NESTED_KEYS = (
    MANPOWER_QUOTA_ENFORCEMENT_V1,
    MANPOWER_FLOOR_SUGGESTED_V1,
    MANPOWER_SMV_PANEL_V1,
)


def _check_manpower_flags(current: dict, new_flags: dict) -> list[str]:
    """Nested manpower flags need manpower_control_v1. Switching off is always allowed."""
    changes: list[str] = []
    master_on = is_manpower_control_v1_enabled(new_flags)
    master_was = is_manpower_control_v1_enabled(current)
    master_now = is_manpower_control_v1_enabled(new_flags)
    if master_now != master_was:
        changes.append(f"manpower_control_v1 {'enabled' if master_now else 'disabled'}")
    for key in _MANPOWER_NESTED_KEYS:
        was = current.get(key) is True
        now = new_flags.get(key) is True
        if now and not was and not master_on:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{key} can be switched on only while manpower_control_v1 is on.",
            )
        # Effective on/off (nested helpers already require master) for the audit line.
        eff_was = (
            is_manpower_quota_enforcement_v1_enabled(current)
            if key == MANPOWER_QUOTA_ENFORCEMENT_V1
            else is_manpower_floor_suggested_v1_enabled(current)
            if key == MANPOWER_FLOOR_SUGGESTED_V1
            else is_manpower_smv_panel_v1_enabled(current)
        )
        eff_now = (
            is_manpower_quota_enforcement_v1_enabled(new_flags)
            if key == MANPOWER_QUOTA_ENFORCEMENT_V1
            else is_manpower_floor_suggested_v1_enabled(new_flags)
            if key == MANPOWER_FLOOR_SUGGESTED_V1
            else is_manpower_smv_panel_v1_enabled(new_flags)
        )
        if eff_now != eff_was:
            changes.append(f"{key} {'enabled' if eff_now else 'disabled'}")
    return changes


async def _assert_manpower_enforcement_ready(db: AsyncSession, tenant_id: int) -> None:
    """Before switching enforcement on: need at least one sanctioned cell and one explicit approver."""
    from app.common.permissions import PERMISSION_HR_MANPOWER_EXCEPTION_APPROVE, explicit_permission_granted
    from app.models.hr_manpower import HrManpowerSanctionedStrength

    sanctioned = int(
        (
            await db.execute(
                select(func.count())
                .select_from(HrManpowerSanctionedStrength)
                .where(HrManpowerSanctionedStrength.tenant_id == tenant_id)
            )
        ).scalar_one()
        or 0
    )
    if sanctioned < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Turn on quota enforcement only after you have at least one sanctioned strength row "
                "(HR → Manpower → Sanctioned strength, or Seed from current headcount)."
            ),
        )
    rows = (
        await db.execute(
            select(User.id, Role)
            .join(Role, Role.id == User.role_id)
            .where(
                User.tenant_id == tenant_id,
                or_(Role.tenant_id == tenant_id, Role.tenant_id.is_(None)),
                User.is_active.is_(True),
            )
        )
    ).all()
    approvers = {
        uid
        for uid, role in rows
        if explicit_permission_granted(role=role, permission_key=PERMISSION_HR_MANPOWER_EXCEPTION_APPROVE)
    }
    if len(approvers) < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Quota enforcement needs at least one active user with the explicit permission "
                "'hr.manpower.exception.approve' (Settings → Roles). Admin / wildcard cannot approve exceptions."
            ),
        )


async def _get_tenant_user(db: AsyncSession, tenant_id: int, user_id: int) -> User:
    result = await db.execute(select(User).where(User.id == user_id, User.tenant_id == tenant_id))
    target = result.scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return target


@router.get("/config", response_model=SettingsConfigResponse)
async def get_settings_config(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    return SettingsConfigResponse(
        tenant_id=tenant.id,
        company_name=tenant.name,
        company_code=tenant.company_code,
        domain=tenant.domain,
        logo=tenant.logo,
        tenant_type=tenant.tenant_type,
        default_commission_mode=tenant.default_commission_mode or CommissionMode.EXCLUDE,
        is_active=tenant.is_active,
        feature_flags=with_effective_default_flags(tenant.feature_flags),
        country_code=(tenant.country_code or "").strip() or None,
        timezone=(tenant.timezone or "").strip() or None,
    )


@router.put("/config", response_model=SettingsConfigResponse)
async def update_settings_config(
    body: SettingsConfigUpdate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)

    domain = (body.domain or "").strip() or None
    if domain != tenant.domain:
        existing_domain = await db.execute(
            select(Tenant).where(Tenant.domain == domain, Tenant.id != tenant.id)
        )
        if existing_domain.scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Domain already in use")

    tenant.name = body.company_name.strip()
    tenant.domain = domain
    tenant.logo = (body.logo or "").strip() or None
    tenant.tenant_type = body.tenant_type
    if body.default_commission_mode is not None:
        tenant.default_commission_mode = body.default_commission_mode
    if body.feature_flags is not None:
        try:
            new_flags = normalize_feature_flags(body.feature_flags) or {}
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        # Keys with their own guarded endpoint (approval checks + audit) keep their stored value here.
        current = tenant.feature_flags if isinstance(tenant.feature_flags, dict) else {}
        for key in HR_BD_MANAGED_FLAG_KEYS:
            if key in current:
                new_flags[key] = current[key]
            else:
                new_flags.pop(key, None)
        four_eyes_was = is_payroll_four_eyes_enabled(current)
        four_eyes_now = is_payroll_four_eyes_enabled(new_flags)
        if four_eyes_now and not four_eyes_was:
            approvers = await _count_payroll_approvers(db, tenant.id)
            if approvers < 2:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Payroll four-eyes approval needs at least 2 active admin or manager users; "
                        "otherwise nobody could approve a payroll run."
                    ),
                )
        authority_was = is_user_authority_classes_v1_enabled(current)
        authority_now = is_user_authority_classes_v1_enabled(new_flags)
        if authority_now != authority_was:
            # Only the protected Super Admin may toggle this flag (prevents Class 1 from
            # switching it off then deleting the Super Admin).
            if not bool(getattr(user, "is_tenant_super_admin", False)):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only the company Super Admin can turn user authority classes on or off.",
                )
        if authority_now and not authority_was:
            preflight = await preflight_authority_activation(db, tenant.id)
            if not preflight.ok:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Cannot enable user authority classes yet. "
                        + " ".join(preflight.errors)
                    ),
                )
            if preflight.warnings:
                await log_action(
                    db,
                    tenant_id=tenant.id,
                    user_id=user.id,
                    action="SETTINGS_UPDATE",
                    resource="settings.user_authority_classes_v1",
                    details="Warnings: " + " | ".join(preflight.warnings),
                )
        change_approval_was = is_hr_employee_change_approval_enabled(current)
        change_approval_now = is_hr_employee_change_approval_enabled(new_flags)
        if change_approval_now and not change_approval_was:
            tier1, tier2 = await _employee_change_tier_holders(db, tenant.id)
            if not tier1 or not tier2 or len(tier1 | tier2) < 2:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Employee change approval needs at least one active user with the Tier 1 permission and one "
                        "with the Tier 2 permission (two different people). Set them in Settings → Roles first."
                    ),
                )
        mfg_changes = await _check_mfg_planning_flags(db, tenant.id, current, new_flags)
        manpower_changes = _check_manpower_flags(current, new_flags)
        enforcement_was = is_manpower_quota_enforcement_v1_enabled(current)
        enforcement_now = is_manpower_quota_enforcement_v1_enabled(new_flags)
        if enforcement_now and not enforcement_was:
            await _assert_manpower_enforcement_ready(db, tenant.id)
        predictive_turned_off = _predictive_effective(current) and not _predictive_effective(new_flags)
        tenant.feature_flags = new_flags
        for change in [*mfg_changes, *manpower_changes]:
            await log_action(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                action="SETTINGS_UPDATE",
                resource="settings.mfg_planning_flags",
                details=f"Manufacturing planning switch: {change}",
            )
        if predictive_turned_off:
            # Plan 15 section 17.5 (a): close the predictive alerts in the same transaction.
            from app.modules.mfg_planning.predictive_writer import resolve_all_mfg_alerts

            resolved = await resolve_all_mfg_alerts(db, tenant.id)
            await log_action(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                action="SETTINGS_UPDATE",
                resource="settings.mfg_planning_flags",
                details=f"Manufacturing predictive alerts resolved after switching off: {resolved}",
            )
        if change_approval_now != change_approval_was:
            await log_action(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                action="SETTINGS_UPDATE",
                resource="settings.hr_employee_change_approval",
                details=f"Employee change approval (Tier 1 / Tier 2) {'enabled' if change_approval_now else 'disabled'}",
            )
        if four_eyes_now != four_eyes_was:
            await log_action(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                action="SETTINGS_UPDATE",
                resource="settings.payroll_four_eyes_approval",
                details=f"Payroll four-eyes approval {'enabled' if four_eyes_now else 'disabled'}",
            )
        if authority_now != authority_was:
            await log_action(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                action="SETTINGS_UPDATE",
                resource="settings.user_authority_classes_v1",
                details=f"User authority classes {'enabled' if authority_now else 'disabled'}",
            )
        override_was = is_hr_month_end_attendance_override_v1_enabled(current)
        override_now = is_hr_month_end_attendance_override_v1_enabled(new_flags)
        if override_now != override_was:
            await log_action(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                action="SETTINGS_UPDATE",
                resource="settings.hr_month_end_attendance_override_v1",
                details=f"Month-end attendance override {'enabled' if override_now else 'disabled'}",
            )
    if body.country_code is not None:
        cc = (body.country_code or "").strip().upper() or None
        tenant.country_code = cc
    if body.timezone is not None:
        tenant.timezone = (body.timezone or "").strip() or None
    await db.flush()
    await db.refresh(tenant)

    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_UPDATE",
        resource="settings.config",
        details=f"Updated company profile for tenant {tenant.id}",
    )

    return SettingsConfigResponse(
        tenant_id=tenant.id,
        company_name=tenant.name,
        company_code=tenant.company_code,
        domain=tenant.domain,
        logo=tenant.logo,
        tenant_type=tenant.tenant_type,
        default_commission_mode=tenant.default_commission_mode or CommissionMode.EXCLUDE,
        is_active=tenant.is_active,
        feature_flags=with_effective_default_flags(tenant.feature_flags),
        country_code=(tenant.country_code or "").strip() or None,
        timezone=(tenant.timezone or "").strip() or None,
    )


@lru_cache(maxsize=1)
def _cached_permissions_registry_payload() -> dict:
    # Built only from static constants in app.common.permissions; callers must not mutate it.
    return permissions_registry_api_payload()


@router.get("/permissions-registry")
async def get_permissions_registry(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the canonical permission tree for the Roles UI (admin only)."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    return _cached_permissions_registry_payload()


@router.get("/admin-readiness")
async def get_admin_readiness(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Go-live master-data readiness checklist (Wave 1B). Admin only; read-only."""
    from app.modules.settings.admin_readiness_service import build_admin_readiness

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    return await build_admin_readiness(db, tenant)


@router.get("/roles/{role_id}/rbac-explain")
async def explain_settings_role_rbac(
    role_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Plain-language RBAC summary for one role (Wave 1B). Admin only."""
    from app.modules.settings.admin_readiness_service import explain_rbac_role

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    role = await _get_tenant_role(db, tenant.id, role_id)
    return explain_rbac_role(role)


@router.get("/roles", response_model=list[SettingsRoleResponse])
async def list_settings_roles(
    limit: int = Query(default=500, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    result = await db.execute(select(Role).where(Role.tenant_id == tenant.id).order_by(Role.display_name.asc()).offset(offset).limit(limit))
    rows = result.scalars().all()
    return [
        SettingsRoleResponse(
            id=r.id,
            tenant_id=r.tenant_id,
            name=r.name,
            display_name=r.display_name,
            permissions=r.permissions or {},
            is_system=bool(getattr(r, "is_system", False)),
        )
        for r in rows
    ]


@router.post("/roles", response_model=SettingsRoleResponse, status_code=status.HTTP_201_CREATED)
async def create_settings_role(
    body: SettingsRoleCreate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    role_name = body.name.strip().lower()
    existing = await db.execute(
        select(Role).where(func.lower(Role.name) == role_name, Role.tenant_id == tenant.id)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Role name already exists")

    role = Role(
        tenant_id=tenant.id,
        name=role_name,
        display_name=body.display_name.strip(),
        permissions=body.permissions or {},
    )
    db.add(role)
    await db.flush()
    await db.refresh(role)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_ROLE_CREATE",
        resource="settings.role",
        details=f"Created role {role.name}",
    )
    return SettingsRoleResponse(
        id=role.id,
        tenant_id=role.tenant_id,
        name=role.name,
        display_name=role.display_name,
        permissions=role.permissions or {},
        is_system=bool(getattr(role, "is_system", False)),
    )


@router.patch("/roles/{role_id}", response_model=SettingsRoleResponse)
async def update_settings_role(
    role_id: int,
    body: SettingsRoleUpdate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    role = await _get_tenant_role(db, tenant.id, role_id)

    if body.display_name is not None:
        role.display_name = body.display_name.strip()
    if body.permissions is not None:
        role.permissions = body.permissions

    await db.flush()
    await db.refresh(role)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_ROLE_UPDATE",
        resource="settings.role",
        details=f"Updated role {role.name}",
    )
    return SettingsRoleResponse(
        id=role.id,
        tenant_id=role.tenant_id,
        name=role.name,
        display_name=role.display_name,
        permissions=role.permissions or {},
        is_system=bool(getattr(role, "is_system", False)),
    )


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_settings_role(
    role_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    role = await _get_tenant_role(db, tenant.id, role_id)
    if _is_protected_role(role):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="System roles cannot be deleted",
        )

    role_users = await db.execute(
        select(func.count()).select_from(User).where(User.tenant_id == tenant.id, User.role_id == role.id)
    )
    user_count = role_users.scalar() or 0
    if user_count > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Role is assigned to users. Reassign users before delete.",
        )

    await db.delete(role)
    await db.flush()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_ROLE_DELETE",
        resource="settings.role",
        details=f"Deleted role {role.name}",
    )


@router.get("/users/linkable-employees", response_model=list[LinkableEmployeeRow])
async def list_linkable_employees(
    search: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=25, ge=1, le=50),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Active employees not yet linked to a login (for user create/edit picker)."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    rows = await search_linkable_employees(db, tenant_id=tenant.id, search=search, limit=limit)
    return [LinkableEmployeeRow(**row) for row in rows]


@router.get("/users", response_model=list[SettingsUserResponse])
async def list_settings_users(
    limit: int = Query(default=500, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    result = await db.execute(
        select(User, Role)
        .join(Role, User.role_id == Role.id)
        .where(User.tenant_id == tenant.id)
        .order_by(User.id.asc())
        .offset(offset)
        .limit(limit)
    )
    rows = result.all()
    return [await _settings_user_response(db, tenant.id, u, r) for u, r in rows]


@router.post("/users", response_model=SettingsUserResponse, status_code=status.HTTP_201_CREATED)
async def create_settings_user(
    body: SettingsUserCreate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    flag_on = is_user_authority_classes_v1_enabled(tenant.feature_flags)
    if flag_on:
        # Ignore client role_id — Class + modules are the source of truth (no stealth admin role).
        role = await resolve_role_for_authority_class(
            db,
            tenant_id=tenant.id,
            authority_class=(body.authority_class or "").strip().upper() or "CLASS_4",
            role_id=None,
        )
    else:
        if body.role_id is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="role_id is required")
        role = await _get_tenant_role(db, tenant.id, body.role_id)

    email_value = body.email.strip().lower()
    uname_in = (body.username or "").strip() or None
    if uname_in:
        username_lower = uname_in.lower()
        existing = await db.execute(
            select(User).where(
                User.tenant_id == tenant.id,
                (func.lower(User.email) == email_value)
                | (
                    User.username.isnot(None) & (func.lower(User.username) == username_lower)
                ),
            )
        )
    else:
        existing = await db.execute(
            select(User).where(User.tenant_id == tenant.id, func.lower(User.email) == email_value)
        )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User with same email or username already exists",
        )

    if body.is_active:
        await assert_can_add_user(db, tenant.id)
    final_username = uname_in or await generate_unique_username_for_tenant(db, tenant.id, email_value)
    new_user = User(
        tenant_id=tenant.id,
        role_id=role.id,
        email=email_value,
        username=final_username,
        password_hash=await hash_password(body.password),
        first_name=(body.first_name or "").strip() or None,
        last_name=(body.last_name or "").strip() or None,
        is_active=body.is_active,
        invited_by_user_id=user.id,
    )
    db.add(new_user)
    await db.flush()
    await db.refresh(new_user)
    await apply_authority_on_create(
        db,
        tenant_id=tenant.id,
        user=new_user,
        feature_flags=tenant.feature_flags,
        authority_class=body.authority_class,
        module_grants=body.module_grants,
        employee_id=body.employee_id,
    )
    await db.refresh(new_user)
    try:
        await send_staff_welcome_email(
            to_email=new_user.email,
            recipient_name=new_user.first_name or new_user.email,
            tenant_name=tenant.name,
            company_code=tenant.company_code,
        )
    except Exception as exc:
        logger.warning("Welcome email failed for new user_id=%s: %s", new_user.id, exc)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_USER_CREATE",
        resource="settings.user",
        details=f"Created user {new_user.email}",
    )
    return await _settings_user_response(db, tenant.id, new_user, role)


@router.patch("/users/{target_user_id}", response_model=SettingsUserResponse)
async def update_settings_user(
    target_user_id: int,
    body: SettingsUserUpdate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    target = await _get_tenant_user(db, tenant.id, target_user_id)
    assert_super_admin_protected(
        target,
        feature_flags=tenant.feature_flags,
        actor=user,
        action="edit",
    )

    if body.role_id is not None:
        role = await _get_tenant_role(db, tenant.id, body.role_id)
        target.role_id = role.id

    if body.email is not None:
        new_email = body.email.strip().lower()
        existing_email = await db.execute(
            select(User).where(
                User.tenant_id == tenant.id,
                func.lower(User.email) == new_email,
                User.id != target.id,
            )
        )
        if existing_email.scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already in use")
        target.email = new_email

    if body.username is not None:
        new_username = body.username.strip()
        existing_username = await db.execute(
            select(User).where(
                User.tenant_id == tenant.id,
                User.username.isnot(None),
                func.lower(User.username) == new_username.lower(),
                User.id != target.id,
            )
        )
        if existing_username.scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Username already in use")
        target.username = new_username

    if body.first_name is not None:
        target.first_name = body.first_name.strip() or None
    if body.last_name is not None:
        target.last_name = body.last_name.strip() or None
    if body.is_active is not None:
        if body.is_active and not target.is_active:
            await assert_can_add_user(db, tenant.id)
        target.is_active = body.is_active
    if body.password is not None:
        target.password_hash = await hash_password(body.password)

    await apply_authority_on_update(
        db,
        tenant_id=tenant.id,
        user=target,
        feature_flags=tenant.feature_flags,
        authority_class=body.authority_class,
        module_grants=body.module_grants,
        employee_id=body.employee_id,
        clear_employee_link=bool(body.clear_employee_link),
        authority_fields_provided=body.authority_class is not None or body.module_grants is not None,
    )

    await db.flush()
    await db.refresh(target)
    role_result = await db.execute(select(Role).where(Role.id == target.role_id))
    role = role_result.scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User role not found")
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_USER_UPDATE",
        resource="settings.user",
        details=f"Updated user {target.username}",
    )
    return await _settings_user_response(db, tenant.id, target, role)


@router.post("/users/{target_user_id}/deactivate", response_model=SettingsUserResponse)
async def deactivate_settings_user(
    target_user_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    target = await _get_tenant_user(db, tenant.id, target_user_id)
    assert_super_admin_protected(
        target,
        feature_flags=tenant.feature_flags,
        actor=user,
        action="deactivate",
    )
    if target.id == user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot deactivate your own account")
    target.is_active = False
    await db.flush()
    await db.refresh(target)
    role = await _get_tenant_role(db, tenant.id, target.role_id)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_USER_DEACTIVATE",
        resource="settings.user",
        details=f"Deactivated user {target.username}",
    )
    return await _settings_user_response(db, tenant.id, target, role)


@router.post("/users/{target_user_id}/sign-out-devices", response_model=SettingsUserResponse)
async def sign_out_settings_user_devices(
    target_user_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """End every signed-in session of a user (for example a lost phone). The account stays active."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    target = await _get_tenant_user(db, tenant.id, target_user_id)
    assert_super_admin_protected(
        target,
        feature_flags=tenant.feature_flags,
        actor=user,
        action="sign out",
    )
    if not is_single_session_enforced(tenant.feature_flags):
        # Tokens carry no session version while single-session is off, so there is nothing to end.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Signing out devices needs single-session enforcement. Deactivate the user instead.",
        )
    target.auth_session_version = int(target.auth_session_version or 0) + 1
    await db.flush()
    from app.modules.auth.session_service import ENDED_SIGNED_OUT_BY_ADMIN, close_open_sessions

    await close_open_sessions(
        db,
        tenant_id=tenant.id,
        user_id=target.id,
        reason=ENDED_SIGNED_OUT_BY_ADMIN,
    )
    await db.refresh(target)
    role = await _get_tenant_role(db, tenant.id, target.role_id)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_USER_SIGN_OUT_DEVICES",
        resource="settings.user",
        details=f"Signed out all devices of user {target.username}",
    )
    return await _settings_user_response(db, tenant.id, target, role)


@router.post("/users/{target_user_id}/activate", response_model=SettingsUserResponse)
async def activate_settings_user(
    target_user_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    target = await _get_tenant_user(db, tenant.id, target_user_id)
    if not target.is_active:
        await assert_can_add_user(db, tenant.id)
    target.is_active = True
    await db.flush()
    await db.refresh(target)
    role = await _get_tenant_role(db, tenant.id, target.role_id)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_USER_ACTIVATE",
        resource="settings.user",
        details=f"Activated user {target.username}",
    )
    return await _settings_user_response(db, tenant.id, target, role)


@router.delete("/users/{target_user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_settings_user(
    target_user_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    target = await _get_tenant_user(db, tenant.id, target_user_id)
    assert_super_admin_protected(
        target,
        feature_flags=tenant.feature_flags,
        actor=user,
        action="delete",
    )
    if target.id == user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot delete your own account")
    username = target.username
    await db.delete(target)
    await db.flush()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_USER_DELETE",
        resource="settings.user",
        details=f"Deleted user {username}",
    )


@router.get("/audit", response_model=SettingsAuditLogListResponse)
async def list_settings_audit_logs(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(default=None),
    resource: str | None = Query(default=None),
    user_id: int | None = Query(default=None),
    search: str | None = Query(default=None),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    category: str | None = Query(default=None, description="auth | data | approval | report"),
    ip_address: str | None = Query(default=None),
):
    """Tenant-admin User Activity list. Technical API_REQUEST / API_ERROR rows are never returned."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    return await list_tenant_audit_logs(
        db,
        tenant_id=tenant.id,
        limit=limit,
        offset=offset,
        action=action,
        resource=resource,
        user_id=user_id,
        search=search,
        created_from=created_from,
        created_to=created_to,
        category=category,
        ip_address=ip_address,
    )


@router.get("/my-activity", response_model=SettingsAuditLogListResponse)
async def list_my_activity_logs(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(default=None),
    resource: str | None = Query(default=None),
    search: str | None = Query(default=None),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    category: str | None = Query(default=None, description="auth | data | approval | report"),
    ip_address: str | None = Query(default=None),
):
    """Any signed-in staff user can see only their own business activity rows."""
    _ensure_user_tenant(user, tenant)
    return await list_tenant_audit_logs(
        db,
        tenant_id=tenant.id,
        limit=limit,
        offset=offset,
        action=action,
        resource=resource,
        user_id=user.id,
        search=search,
        created_from=created_from,
        created_to=created_to,
        category=category,
        ip_address=ip_address,
    )


@router.get("/user-sessions", response_model=UserLoginSessionListResponse)
async def list_settings_user_sessions(
    request: Request,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    user_id: int | None = Query(default=None),
    active_only: bool = Query(default=False),
):
    """Tenant-admin list of login sessions (empty while USER_SESSION_TRACKING_ENABLED is off)."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    return await list_login_sessions(
        db,
        tenant_id=tenant.id,
        limit=limit,
        offset=offset,
        user_id=user_id,
        active_only=active_only,
        current_session_id=getattr(request.state, "auth_session_id", None),
    )


@router.get("/my-sessions", response_model=UserLoginSessionListResponse)
async def list_my_sessions(
    request: Request,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    active_only: bool = Query(default=False),
):
    """Signed-in user sees only their own login sessions."""
    _ensure_user_tenant(user, tenant)
    return await list_login_sessions(
        db,
        tenant_id=tenant.id,
        limit=limit,
        offset=offset,
        user_id=user.id,
        active_only=active_only,
        current_session_id=getattr(request.state, "auth_session_id", None),
    )


@router.post("/my-sessions/sign-out-others", response_model=SignOutOtherSessionsResponse)
async def sign_out_my_other_sessions(
    request: Request,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """End every other device session for the signed-in user and return a fresh token for this browser."""
    _ensure_user_tenant(user, tenant)
    if getattr(request.state, "impersonator_admin_id", None) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot sign out devices while support is signed in as you",
        )
    current_sid = getattr(request.state, "auth_session_id", None)
    # Bump version so other JWTs stop working (when single-session enforcement checks sv).
    user.auth_session_version = int(user.auth_session_version or 0) + 1
    new_sv = int(user.auth_session_version)
    await db.flush()
    closed = await close_open_sessions(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        reason=ENDED_SIGNED_OUT_BY_USER,
        except_session_id=current_sid,
    )
    # Keep this browser on a tracked session with the new version.
    sid = current_sid or new_session_id()
    if session_tracking_enabled():
        if current_sid:
            from sqlalchemy import update
            from app.models.user_login_session import UserLoginSession

            await db.execute(
                update(UserLoginSession)
                .where(
                    UserLoginSession.tenant_id == tenant.id,
                    UserLoginSession.user_id == user.id,
                    UserLoginSession.session_id == current_sid,
                    UserLoginSession.logout_at.is_(None),
                )
                .values(session_version=new_sv)
            )
        else:
            await create_login_session(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=sid,
                session_version=new_sv,
                ip_address=None,
                user_agent=request.headers.get("user-agent"),
                supersede_others=False,
            )  # keep current browser session after sign-out-others; ignore new-device flag
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SETTINGS_USER_SIGN_OUT_DEVICES",
        resource="settings.user",
        details=f"User signed out other devices (closed={closed})",
    )
    token = create_access_token(
        subject=user.id,
        session_version=new_sv if is_single_session_enforced(tenant.feature_flags) else None,
        tenant_id=tenant.id,
        session_id=sid,
    )
    return SignOutOtherSessionsResponse(access_token=token, tenant_id=tenant.id, closed_count=closed)


async def _backup_status_response(db: AsyncSession, tenant_id: int) -> BackupStatusResponse:
    latest_full = await backup_status.latest_full_backup(db)
    open_request = await backup_status.open_backup_request(db, tenant_id, latest_full)
    st = backup_status.derive_backup_state(latest_full, open_request)
    return BackupStatusResponse(
        enabled=latest_full is not None,
        provider="server-pg_dump" if latest_full is not None else "not-configured",
        retention_days=backup_status.DEFAULT_RETENTION_DAYS,
        last_backup_at=st.at,
        last_backup_status=st.state,
        last_backup_note=st.note,
        state=st.state,
        requested_at=st.requested_at,
        size_bytes=st.size_bytes,
        checksum_recorded=st.checksum_recorded,
        restore_available=False,
    )


@router.get("/backup/history", response_model=list[BackupHistoryRow])
async def list_backup_history(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=100),
):
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    jobs = await backup_status.tenant_backup_history(db, tenant.id, limit)
    fulls = [j for j in jobs if j.backup_type == backup_status.BACKUP_TYPE_FULL]
    request_ids = [j.id for j in jobs if j.backup_type == backup_status.BACKUP_TYPE_REQUEST]
    requested_by: dict[int, int | None] = {}
    if request_ids:
        logs = (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "BACKUP_REQUESTED",
                    AuditLog.details.in_([f"backup_job:{rid}" for rid in request_ids]),
                )
            )
        ).scalars().all()
        for lg in logs:
            requested_by[int(str(lg.details).split(":", 1)[1])] = lg.user_id
    rows: list[BackupHistoryRow] = []
    for j in jobs:
        is_request = j.backup_type == backup_status.BACKUP_TYPE_REQUEST
        rows.append(
            BackupHistoryRow(
                id=j.id,
                created_at=j.created_at,
                status=backup_status.history_row_state(j, fulls),
                note="Backup requested from Settings" if is_request else "Server database backup",
                initiated_by_user_id=requested_by.get(j.id) if is_request else None,
                kind="tenant_request" if is_request else "server_backup",
                size_bytes=None if is_request else j.size_bytes,
            )
        )
    return rows


@router.post("/backup/restore/{backup_log_id}", response_model=BackupStatusResponse)
async def trigger_backup_restore(
    backup_log_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """In-app restore is not available: restores are done by the platform operator (restore runbook)."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=(
            "In-app restore is unavailable. A restore replaces the whole database, so it is performed by "
            "the platform operator. Contact support with the backup time you need."
        ),
    )


@router.get("/backup/status", response_model=BackupStatusResponse)
async def get_backup_status(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_user_tenant(user, tenant)
    return await _backup_status_response(db, tenant.id)


@router.post("/backup/trigger", response_model=BackupStatusResponse)
async def trigger_backup(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Record a backup request for the platform operator. This does not claim a backup has run."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    latest_full = await backup_status.latest_full_backup(db)
    if await backup_status.open_backup_request(db, tenant.id, latest_full) is None:
        job = BackupJob(
            tenant_id=tenant.id,
            backup_type=backup_status.BACKUP_TYPE_REQUEST,
            status="queued",
            created_at=datetime.utcnow(),
        )
        db.add(job)
        await db.flush()
        await log_action(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            action="BACKUP_REQUESTED",
            resource="settings.backup",
            details=f"backup_job:{job.id}",
        )
    return await _backup_status_response(db, tenant.id)


@router.get("/pricing", response_model=SettingsPricingResponse)
async def get_settings_pricing(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return current plan, seats, entitlements, and upgrade options for the tenant."""
    from app.common.plan_enforcer import get_seat_usage
    from app.models import BillingPayment, PlatformPlan, PlatformPlanVersion, TenantSubscription
    from app.modules.billing_catalog.manual_billing_service import payment_instructions_payload
    from app.modules.billing_catalog.service import resolve_effective_plan_limits

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)

    limits = await resolve_effective_plan_limits(db, tenant.id)
    sub: TenantSubscription | None = limits["subscription"]
    plan: PlatformPlan | None = limits["plan"]
    version: PlatformPlanVersion | None = limits["plan_version"]
    usage = await get_seat_usage(db, tenant.id)
    max_seats = int(limits["max_users"] or 0) or None

    features_map = limits.get("features_included") or {}
    feature_labels = [k for k, v in features_map.items() if v is True]

    currency = (sub.billing_currency if sub and sub.billing_currency else None) or (
        "BDT" if (tenant.country_code or "BD").upper() == "BD" else "USD"
    )
    instructions = payment_instructions_payload(currency=currency)

    upgrades: list[dict] = []
    public_plans = (
        await db.execute(
            select(PlatformPlan)
            .where(PlatformPlan.is_active.is_(True), PlatformPlan.is_public.is_(True))
            .order_by(PlatformPlan.sort_order.asc())
        )
    ).scalars().all()
    for p in public_plans:
        if plan and p.id == plan.id:
            continue
        upgrades.append(
            {
                "code": p.code,
                "display_name": p.name,
                "max_users": p.max_users,
                "price_monthly_bdt": str(p.price_monthly_bdt) if p.price_monthly_bdt is not None else None,
                "price_monthly_usd": str(p.price_monthly_usd) if p.price_monthly_usd is not None else None,
            }
        )

    pending_pays = (
        await db.execute(
            select(BillingPayment)
            .where(BillingPayment.tenant_id == tenant.id, BillingPayment.status == "pending")
            .order_by(BillingPayment.id.desc())
            .limit(20)
        )
    ).scalars().all()
    pending_rows = [
        {
            "id": pay.id,
            "amount": str(pay.amount),
            "reference": pay.reference,
            "status": pay.status,
            "created_at": pay.created_at.isoformat() if pay.created_at else None,
        }
        for pay in pending_pays
    ]

    return SettingsPricingResponse(
        plan=plan.code if plan else "trial",
        display_name=(version.display_name if version else None) or (plan.name if plan else "Trial"),
        max_users=max_seats,
        features=feature_labels or (["Full access"] if not plan else []),
        subscription_status=sub.status if sub else None,
        plan_version_id=version.id if version else None,
        used_seats=usage["used_seats"],
        active_users=usage["active_users"],
        pending_invitations=usage["pending_invitations"],
        max_seats=max_seats,
        billing_country_code=sub.billing_country_code if sub else tenant.country_code,
        billing_currency=currency,
        payment_instructions=instructions["instructions"],
        receiving_account_id=instructions["receiving_account_id"],
        available_upgrades=upgrades,
        pending_payment_requests=pending_rows,
        entitlements=dict(features_map),
    )


def _require_commercial_freemium(tenant: Tenant) -> None:
    flags = tenant.feature_flags if isinstance(tenant.feature_flags, dict) else {}
    if flags.get("commercial_freemium_v1") is not True:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PLAN_FEATURE_LOCKED",
                "feature": "commercial_freemium_v1",
                "message": "Freemium billing is not enabled for this company",
            },
        )


@router.post("/billing/payment-requests", status_code=status.HTTP_201_CREATED)
async def create_settings_payment_request(
    body: dict,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Submit a manual bank/wire payment reference for plan upgrade (never activates)."""
    from app.modules.billing_catalog.manual_billing_service import create_manual_payment_request
    from app.modules.billing_catalog.service import get_plan_by_code, get_published_version

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    _require_commercial_freemium(tenant)

    plan_code = str(body.get("plan_code") or "").strip()
    reference = str(body.get("reference") or "").strip()
    billing_cycle = str(body.get("billing_cycle") or "monthly").strip()
    request_id = str(body.get("request_id") or "").strip() or None
    if not plan_code or not reference:
        raise HTTPException(status_code=400, detail="plan_code and reference are required")

    plan = await get_plan_by_code(db, plan_code)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")
    version = await get_published_version(db, plan)
    if version is None:
        raise HTTPException(status_code=400, detail="Plan has no published version")

    invoice, payment = await create_manual_payment_request(
        db,
        tenant=tenant,
        user_id=user.id,
        target_plan=plan,
        billing_cycle=billing_cycle,
        reference=reference,
        request_id=request_id,
        notes=str(body.get("notes") or "").strip() or None,
    )
    await db.commit()
    return {
        "invoice_id": invoice.id,
        "payment_id": payment.id,
        "status": payment.status,
        "amount": str(payment.amount),
        "currency": invoice.currency,
    }


@router.post("/billing/downgrade-preview")
async def settings_downgrade_preview(
    body: dict,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Read-only preview of what a plan downgrade would change."""
    from app.modules.billing_catalog.downgrade_service import build_downgrade_preview

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    _require_commercial_freemium(tenant)
    plan_code = str(body.get("plan_code") or "").strip()
    if not plan_code:
        raise HTTPException(status_code=400, detail="plan_code is required")
    return await build_downgrade_preview(db, tenant=tenant, target_plan_code=plan_code)


@router.post("/billing/downgrade")
async def settings_downgrade_apply(
    body: dict,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Apply an atomic downgrade: retain selected seats, revoke others, keep business data."""
    from app.modules.billing_catalog.downgrade_service import apply_downgrade

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    _require_commercial_freemium(tenant)
    plan_code = str(body.get("plan_code") or "").strip()
    retain_raw = body.get("retain_user_ids") or []
    if not plan_code:
        raise HTTPException(status_code=400, detail="plan_code is required")
    if not isinstance(retain_raw, list):
        raise HTTPException(status_code=400, detail="retain_user_ids must be a list")
    retain_ids = [int(x) for x in retain_raw]
    result = await apply_downgrade(
        db,
        tenant=tenant,
        acting_user=user,
        target_plan_code=plan_code,
        retain_user_ids=retain_ids,
    )
    await db.commit()
    return result


@router.get("/cheque-templates", response_model=SettingsChequeTemplatesListResponse)
async def list_settings_cheque_templates(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Stub: list cheque templates for the tenant (empty until implemented)."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    return SettingsChequeTemplatesListResponse(items=[], total=0)


@router.post("/demo/reset")
async def reset_phase1_demo(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Admin-only: re-run Phase 1.5 demo seed for this tenant (DEMO* codes or demo_mode)."""
    from app.common.tenant_feature_keys import DEMO_MODE_ENABLED, is_demo_mode_enabled
    from app.seeds.phase1_demo import _is_demo_tenant_code, run_phase1_demo_seed

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)

    code = (tenant.company_code or "").strip().upper()
    allowed = _is_demo_tenant_code(code) or is_demo_mode_enabled(tenant.feature_flags)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Reset Demo is only allowed for DEMO* tenants or when "
                f"feature flag '{DEMO_MODE_ENABLED}' is enabled."
            ),
        )

    result = await run_phase1_demo_seed(
        db,
        company_code=code,
        reset=True,
        force=True,
        create_tenant=False,
    )
    logger.info("Phase 1.5 demo reset by user=%s tenant=%s status=%s", user.id, tenant.id, result.get("status"))
    return {
        "ok": True,
        "status": result.get("status"),
        "order_code": (result.get("summary") or {}).get("order_code") or result.get("order_code"),
        "narrative": result.get("narrative"),
        "credentials": result.get("credentials"),
        "summary": result.get("summary"),
        "counts": result.get("counts"),
    }


class AuthorityCutoverApplyBody(BaseModel):
    """Confirm user ids to apply. Omit confirm_user_ids to apply all non-blocked proposals.

    Unresolved users always block apply (no client override).
    """

    confirm_user_ids: list[int] | None = None


@router.post("/authority-cutover/dry-run")
async def authority_cutover_dry_run(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Propose Super Admin / Class / modules for every user. Does not change users or enable the flag."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    from app.common.authority.cutover import dry_run_cutover
    from app.modules.audit.service import log_action

    result = await dry_run_cutover(db, tenant_id=tenant.id)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="AUTHORITY_CUTOVER_DRY_RUN",
        resource=f"tenant:{tenant.id}",
        details=f"proposals={len(result.get('proposals') or [])} unresolved={result.get('unresolved_count')}",
    )
    await db.commit()
    return result


@router.post("/authority-cutover/apply")
async def authority_cutover_apply(
    body: AuthorityCutoverApplyBody,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Apply confirmed cutover proposals (class + modules + Super Admin). Does not enable the flag."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    from app.common.authority.cutover import apply_cutover
    from app.modules.audit.service import log_action

    result = await apply_cutover(
        db,
        tenant_id=tenant.id,
        actor=user,
        confirm_user_ids=body.confirm_user_ids,
        allow_unresolved=False,
    )
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="AUTHORITY_CUTOVER_APPLY",
        resource=f"tenant:{tenant.id}",
        details=f"applied={result.get('applied')} skipped={result.get('skipped')}",
    )
    await db.commit()
    return result


@router.post("/authority-cutover/restore")
async def authority_cutover_restore(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Restore class/modules/super from immutable originals. Role rows stay untouched."""
    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    from app.common.authority.cutover import restore_cutover
    from app.modules.audit.service import log_action

    result = await restore_cutover(db, tenant_id=tenant.id, actor=user)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="AUTHORITY_CUTOVER_RESTORE",
        resource=f"tenant:{tenant.id}",
        details=f"restored={result.get('restored')}",
    )
    await db.commit()
    return result


# --- Permission matrix (current user) + outbound webhooks (admin) -------------------------


class OutboundWebhookCreateBody(BaseModel):
    name: str
    target_url: str
    event_allowlist: list[str]
    secret: str | None = None


class OutboundWebhookUpdateBody(BaseModel):
    name: str | None = None
    target_url: str | None = None
    event_allowlist: list[str] | None = None
    is_active: bool | None = None
    rotate_secret: bool = False


@router.get("/my-permissions")
async def get_my_permissions_summary(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Read-only summary of the signed-in user's role permissions + registry keys."""
    _ensure_user_tenant(user, tenant)
    role = None
    if user.role_id:
        role = await db.get(Role, user.role_id)
        if role and role.tenant_id != tenant.id:
            role = None
    perms = role.permissions if role and isinstance(role.permissions, dict) else {}
    registry = _cached_permissions_registry_payload()
    module_rows: list[dict] = []
    known_keys: list[str] = []
    for mod in registry.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        access = mod.get("access_key")
        if isinstance(access, str) and access:
            known_keys.append(access)
            module_rows.append(
                {
                    "id": mod.get("id"),
                    "label": mod.get("label"),
                    "access_key": access,
                }
            )
    for gkey in registry.get("governance_toggle_keys") or []:
        if isinstance(gkey, str) and gkey:
            known_keys.append(gkey)
    # Include explicit keys already stored on the role (e.g. merch.bom.freeze).
    for rk in perms.keys():
        if isinstance(rk, str) and rk not in known_keys:
            known_keys.append(rk)
    seen: set[str] = set()
    flat_keys: list[str] = []
    for k in known_keys:
        if k not in seen:
            seen.add(k)
            flat_keys.append(k)
    effective: dict[str, str] = {}
    wildcard = perms.get("*") is True
    for key in flat_keys:
        if perms.get(key) is False:
            effective[key] = "deny"
        elif wildcard or perms.get(key) is True:
            effective[key] = "allow"
        else:
            effective[key] = "default_allow"
    return {
        "user_id": user.id,
        "tenant_id": tenant.id,
        "role_id": role.id if role else None,
        "role_name": role.name if role else None,
        "role_display_name": role.display_name if role else None,
        "role_permissions": perms,
        "modules": module_rows,
        "effective_keys": effective,
        "registry_key_count": len(flat_keys),
        "activity_path": "/app/settings/activity-logs",
        "roles_path": "/app/settings/roles",
        "note": "Missing permission keys default to allow; explicit false denies. Hiding a UI control is never the security control.",
    }


@router.get("/outbound-webhooks/catalog")
async def outbound_webhook_event_catalog(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Documented event names for outbound webhooks (admin)."""
    from app.modules.integrations.outbound_webhooks import CATALOG_EVENTS, require_outbound_webhooks_flag

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    require_outbound_webhooks_flag(tenant)
    return {
        "events": sorted(CATALOG_EVENTS),
        "signature_header": "X-Prime7-Signature",
        "signature_format": "sha256=<hex>",
    }


@router.get("/outbound-webhooks")
async def list_outbound_webhooks(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.modules.integrations import outbound_webhooks as wh

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    wh.require_outbound_webhooks_flag(tenant)
    rows = await wh.list_endpoints(db, tenant.id)
    return [wh.endpoint_dict(r) for r in rows]


@router.post("/outbound-webhooks", status_code=status.HTTP_201_CREATED)
async def create_outbound_webhook(
    body: OutboundWebhookCreateBody,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.modules.integrations import outbound_webhooks as wh
    from app.database import safe_async_session_rollback

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    wh.require_outbound_webhooks_flag(tenant)
    try:
        row = await wh.create_endpoint(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            name=body.name,
            target_url=body.target_url,
            event_allowlist=body.event_allowlist,
            secret=body.secret,
        )
        await log_action(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            action="OUTBOUND_WEBHOOK_CREATED",
            resource=f"outbound_webhook:{row.id}",
            details=f"name={row.name}",
        )
        await db.commit()
        await db.refresh(row)
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise
    return wh.endpoint_dict(row, include_secret=True)


@router.patch("/outbound-webhooks/{endpoint_id}")
async def update_outbound_webhook(
    endpoint_id: int,
    body: OutboundWebhookUpdateBody,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.modules.integrations import outbound_webhooks as wh
    from app.database import safe_async_session_rollback

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    wh.require_outbound_webhooks_flag(tenant)
    try:
        row = await wh.update_endpoint(
            db,
            tenant_id=tenant.id,
            endpoint_id=endpoint_id,
            name=body.name,
            target_url=body.target_url,
            event_allowlist=body.event_allowlist,
            is_active=body.is_active,
            rotate_secret=body.rotate_secret,
        )
        await log_action(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            action="OUTBOUND_WEBHOOK_UPDATED",
            resource=f"outbound_webhook:{row.id}",
            details=f"name={row.name} rotate_secret={body.rotate_secret}",
        )
        await db.commit()
        await db.refresh(row)
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise
    return wh.endpoint_dict(row, include_secret=body.rotate_secret)


@router.delete("/outbound-webhooks/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_outbound_webhook(
    endpoint_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.modules.integrations import outbound_webhooks as wh
    from app.database import safe_async_session_rollback

    _ensure_user_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    wh.require_outbound_webhooks_flag(tenant)
    try:
        await wh.delete_endpoint(db, tenant_id=tenant.id, endpoint_id=endpoint_id)
        await log_action(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            action="OUTBOUND_WEBHOOK_DELETED",
            resource=f"outbound_webhook:{endpoint_id}",
            details="deleted",
        )
        await db.commit()
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise
    return None

