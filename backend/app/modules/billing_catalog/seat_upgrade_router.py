"""Staff-facing seat upgrade request (no settings.access required)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.tenant import require_tenant
from app.database import get_db
from app.models import Role, Tenant, User
from app.modules.audit.service import log_action_best_effort
from app.modules.notifications.service import notify_user

router = APIRouter(prefix="/billing", tags=["billing-seat-upgrade"])


@router.post("/seat-upgrade-request", status_code=status.HTTP_201_CREATED)
async def request_seat_upgrade(
    request: Request,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")

    # Notify tenant owners / admins (role name) and tenant super admins.
    admin_users = (
        await db.execute(
            select(User)
            .outerjoin(Role, User.role_id == Role.id)
            .where(
                User.tenant_id == tenant.id,
                User.is_active.is_(True),
                or_(
                    User.is_tenant_super_admin.is_(True),
                    Role.name.in_(["admin", "owner", "manager"]),
                ),
            )
        )
    ).scalars().all()

    note = f"{user.email or user.username or 'A teammate'} requested more seats."
    for admin in admin_users:
        notify_user(
            db,
            tenant_id=tenant.id,
            user_id=admin.id,
            kind="seat_upgrade_request",
            title="Seat upgrade requested",
            body=note,
            href="/app/settings/pricing",
            actor_user_id=user.id,
        )

    await log_action_best_effort(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SEAT_UPGRADE_REQUESTED",
        resource="tenant_subscription",
        details=f"user_id={user.id}",
    )
    await db.commit()
    return {"ok": True, "notified": len([a for a in admin_users if a.id != user.id])}
