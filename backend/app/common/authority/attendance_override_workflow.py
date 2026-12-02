"""Month-end attendance override Class 4→3→2→ACTIVE→Class 1 when ``user_authority_classes_v1`` is ON.

Legacy activate/deactivate stays in ``override_service`` (manager/admin when flag OFF).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authority.constants import (
    AUTHORITY_CLASS_1,
    AUTHORITY_CLASS_2,
    AUTHORITY_CLASS_3,
    AUTHORITY_CLASS_4,
    AUTHORITY_SUPER,
    CLASS1_APPROVAL_APPROVED,
    CLASS1_APPROVAL_PENDING,
    CLASS1_APPROVAL_REJECTED,
)
from app.common.authority.policy import (
    is_authority_classes_enabled_for_tenant,
    load_user_module_codes,
    user_has_module,
)
from app.models import User
from app.models.hr_attendance_override import AttendanceOverrideSheet

HR_MODULE = "hr"


def _norm_class(user: User) -> str | None:
    raw = getattr(user, "authority_class", None)
    if raw is None:
        return None
    text = str(raw).strip().upper()
    return text or None


def _super_sod_exempt(user: User) -> bool:
    return bool(getattr(user, "is_tenant_super_admin", False)) or _norm_class(user) == AUTHORITY_SUPER


def _sod_block(user: User, blocked_user_ids: set[int]) -> None:
    if _super_sod_exempt(user):
        return
    if user.id in blocked_user_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Separation of duties: you already acted on an earlier step for this sheet",
        )


async def _require_hr_module(db: AsyncSession, user: User) -> None:
    if bool(getattr(user, "is_tenant_super_admin", False)):
        return
    modules = await load_user_module_codes(db, tenant_id=user.tenant_id, user_id=user.id)
    if not user_has_module(modules, HR_MODULE):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="HR module is required for this attendance override action",
        )


def _require_class(user: User, allowed: set[str]) -> None:
    if bool(getattr(user, "is_tenant_super_admin", False)):
        return
    cls = _norm_class(user)
    if cls == AUTHORITY_SUPER:
        return
    if cls not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Your authority class cannot perform this step (need {', '.join(sorted(allowed))})",
        )


def _authority_enabled(feature_flags: Any) -> bool:
    return is_authority_classes_enabled_for_tenant(feature_flags)


async def assert_can_edit_lines_authority(
    db: AsyncSession,
    *,
    user: User,
    feature_flags: Any,
) -> None:
    if not _authority_enabled(feature_flags):
        return
    await _require_hr_module(db, user)
    _require_class(
        user,
        {AUTHORITY_CLASS_1, AUTHORITY_CLASS_2, AUTHORITY_CLASS_3, AUTHORITY_CLASS_4, AUTHORITY_SUPER},
    )


async def assert_can_submit(
    db: AsyncSession,
    *,
    user: User,
    sheet: AttendanceOverrideSheet,
    feature_flags: Any,
) -> None:
    if not _authority_enabled(feature_flags):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Authority classes are not enabled")
    if (sheet.status or "").upper() != "DRAFT":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only draft sheets can be submitted")
    await _require_hr_module(db, user)
    _require_class(
        user,
        {AUTHORITY_CLASS_1, AUTHORITY_CLASS_2, AUTHORITY_CLASS_3, AUTHORITY_CLASS_4, AUTHORITY_SUPER},
    )


def apply_submit(sheet: AttendanceOverrideSheet, *, user_id: int, when: datetime, reason: str) -> None:
    sheet.status = "SUBMITTED"
    sheet.reason = reason
    sheet.return_reason = None
    sheet.entered_by = user_id
    sheet.entered_at = when
    sheet.checked_by = None
    sheet.checked_at = None
    sheet.recommended_by = None
    sheet.recommended_at = None
    sheet.activated_at = None
    sheet.class1_approval_status = None
    sheet.class1_approved_by = None
    sheet.class1_approved_at = None
    sheet.class1_rejection_reason = None


async def assert_can_check(
    db: AsyncSession,
    *,
    user: User,
    sheet: AttendanceOverrideSheet,
    feature_flags: Any,
) -> None:
    if not _authority_enabled(feature_flags):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Authority classes are not enabled")
    if (sheet.status or "").upper() != "SUBMITTED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Sheet is not awaiting verification")
    await _require_hr_module(db, user)
    _require_class(user, {AUTHORITY_CLASS_3, AUTHORITY_CLASS_1, AUTHORITY_SUPER})
    blocked = {i for i in (sheet.entered_by,) if i is not None}
    _sod_block(user, blocked)


def apply_check(sheet: AttendanceOverrideSheet, *, user_id: int, when: datetime) -> None:
    sheet.status = "CHECKED"
    sheet.checked_by = user_id
    sheet.checked_at = when


async def assert_can_recommend_activate(
    db: AsyncSession,
    *,
    user: User,
    sheet: AttendanceOverrideSheet,
    feature_flags: Any,
) -> None:
    if not _authority_enabled(feature_flags):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Authority classes are not enabled")
    if (sheet.status or "").upper() != "CHECKED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Sheet is not awaiting recommendation")
    await _require_hr_module(db, user)
    _require_class(user, {AUTHORITY_CLASS_2, AUTHORITY_CLASS_1, AUTHORITY_SUPER})
    blocked = {i for i in (sheet.entered_by, sheet.checked_by) if i is not None}
    _sod_block(user, blocked)


def apply_recommend_activate(sheet: AttendanceOverrideSheet, *, user_id: int, when: datetime) -> None:
    sheet.status = "ACTIVE"
    sheet.recommended_by = user_id
    sheet.recommended_at = when
    sheet.activated_at = when
    sheet.class1_approval_status = CLASS1_APPROVAL_PENDING
    sheet.class1_approved_by = None
    sheet.class1_approved_at = None
    sheet.class1_rejection_reason = None


async def assert_can_return(
    db: AsyncSession,
    *,
    user: User,
    sheet: AttendanceOverrideSheet,
    feature_flags: Any,
) -> None:
    if not _authority_enabled(feature_flags):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Authority classes are not enabled")
    status_up = (sheet.status or "").upper()
    if status_up not in {"SUBMITTED", "CHECKED"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Sheet cannot be returned from this status")
    await _require_hr_module(db, user)
    if status_up == "SUBMITTED":
        _require_class(user, {AUTHORITY_CLASS_3, AUTHORITY_CLASS_1, AUTHORITY_SUPER})
    else:
        _require_class(user, {AUTHORITY_CLASS_2, AUTHORITY_CLASS_1, AUTHORITY_SUPER})


def apply_return(sheet: AttendanceOverrideSheet, *, reason: str) -> None:
    sheet.status = "DRAFT"
    sheet.return_reason = reason
    sheet.checked_by = None
    sheet.checked_at = None
    sheet.recommended_by = None
    sheet.recommended_at = None
    sheet.activated_at = None


async def assert_can_class1_approve(
    db: AsyncSession,
    *,
    user: User,
    sheet: AttendanceOverrideSheet,
    feature_flags: Any,
) -> None:
    if not _authority_enabled(feature_flags):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Authority classes are not enabled")
    if (sheet.status or "").upper() != "ACTIVE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only active sheets need Class 1 approval")
    if getattr(sheet, "class1_approval_status", None) != CLASS1_APPROVAL_PENDING:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Sheet is not pending Class 1 approval")
    await _require_hr_module(db, user)
    _require_class(user, {AUTHORITY_CLASS_1, AUTHORITY_SUPER})
    blocked = {
        i
        for i in (sheet.entered_by, sheet.checked_by, sheet.recommended_by)
        if i is not None
    }
    _sod_block(user, blocked)


def apply_class1_approve(sheet: AttendanceOverrideSheet, *, user_id: int, when: datetime) -> None:
    sheet.class1_approval_status = CLASS1_APPROVAL_APPROVED
    sheet.class1_approved_by = user_id
    sheet.class1_approved_at = when


async def assert_can_class1_reject(
    db: AsyncSession,
    *,
    user: User,
    sheet: AttendanceOverrideSheet,
    feature_flags: Any,
) -> None:
    await assert_can_class1_approve(db, user=user, sheet=sheet, feature_flags=feature_flags)


def apply_class1_reject(
    sheet: AttendanceOverrideSheet,
    *,
    user_id: int,
    when: datetime,
    reason: str,
) -> None:
    sheet.status = "DRAFT"
    sheet.class1_approval_status = CLASS1_APPROVAL_REJECTED
    sheet.class1_approved_by = user_id
    sheet.class1_approved_at = when
    sheet.class1_rejection_reason = reason
    sheet.deactivated_by = user_id
    sheet.deactivated_at = when
    sheet.activated_at = None


async def assert_can_deactivate_authority(
    db: AsyncSession,
    *,
    user: User,
    sheet: AttendanceOverrideSheet,
    feature_flags: Any,
) -> None:
    if not _authority_enabled(feature_flags):
        return
    if (sheet.status or "").upper() != "ACTIVE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only active sheets can be deactivated")
    await _require_hr_module(db, user)
    _require_class(user, {AUTHORITY_CLASS_1, AUTHORITY_SUPER})


def apply_deactivate(sheet: AttendanceOverrideSheet, *, user_id: int, when: datetime, reason: str) -> None:
    sheet.status = "DRAFT"
    sheet.deactivated_by = user_id
    sheet.deactivated_at = when
    sheet.activated_at = None
    sheet.class1_approval_status = None
    sheet.return_reason = reason


async def assert_legacy_activate_blocked(
    db: AsyncSession,
    *,
    user: User,
    feature_flags: Any,
) -> None:
    """When authority classes are ON, legacy activate must not bypass the chain."""
    del db, user
    if _authority_enabled(feature_flags):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Use the class approval chain to activate an attendance override sheet",
        )