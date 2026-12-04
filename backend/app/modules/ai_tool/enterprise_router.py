"""Enterprise AI Phases 5-6 HTTP routes (mounted under ``/api/v1/ai-tool/enterprise``).

Every route needs a signed-in tenant user with AI access (router-level ``ai.access`` in main.py) and its own
strict-OFF tenant flag; a flag that is off answers 404. No route writes ERP business records.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.business_date import today_local
from app.common.authz import get_user_role_scoped_to_tenant
from app.common.permissions import assert_manager_role_only
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import (
    is_ai_decision_lifecycle_v1_enabled,
    is_ai_exec_briefing_v1_enabled,
    is_ai_proactive_monitors_v1_enabled,
    is_ai_token_invoice_v1_enabled,
)
from app.database import get_db, safe_async_session_rollback
from app.models import Tenant, User
from app.modules.ai_tool.agent.catalog import AgentContext
from app.modules.ai_tool.authz import ensure_tenant_access, require_ai_access
from app.modules.ai_tool.guardrails import rate_limit_dependency

router = APIRouter(prefix="/ai-tool/enterprise", tags=["ai-tool-enterprise"])
read_limit = Depends(rate_limit_dependency("read"))


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


async def _context(db: AsyncSession, tenant: Tenant, user: User) -> AgentContext:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    return AgentContext(db=db, tenant=tenant, user=user, session_id=0, message_id=None, request_id="enterprise")


async def _require_admin(db: AsyncSession, tenant: Tenant, user: User) -> None:
    ensure_tenant_access(user, tenant)
    role = await get_user_role_scoped_to_tenant(db, user, tenant.id)
    if (role.name if role else "").strip().lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin only")


@router.get("/monitors")
async def list_monitors(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
) -> dict[str, Any]:
    if not is_ai_proactive_monitors_v1_enabled(tenant.feature_flags):
        raise _not_found()
    from app.modules.ai_tool.proactive.monitors import build_monitors

    ctx = await _context(db, tenant, user)
    try:
        items = await build_monitors(ctx)
    except Exception:
        await safe_async_session_rollback(db)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Monitors are unavailable right now")
    return {"monitors": items, "count": len(items)}


@router.get("/briefing")
async def daily_briefing(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
) -> dict[str, Any]:
    if not is_ai_exec_briefing_v1_enabled(tenant.feature_flags):
        raise _not_found()
    from app.modules.ai_tool.proactive.briefing import build_briefing, collect_kpis
    from app.modules.ai_tool.proactive.monitors import build_monitors

    ctx = await _context(db, tenant, user)
    try:
        kpis = await collect_kpis(ctx)
        monitors = (
            await build_monitors(ctx) if is_ai_proactive_monitors_v1_enabled(tenant.feature_flags) else []
        )
    except Exception:
        await safe_async_session_rollback(db)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Briefing is unavailable right now")
    role = await get_user_role_scoped_to_tenant(db, user, tenant.id)
    return build_briefing(role.name if role else None, kpis, monitors, today_local(tenant))


class DecisionCaseCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    source_type: str | None = Field(default=None, max_length=64)
    source_ref: str | None = Field(default=None, max_length=128)


class DecisionCaseTransition(BaseModel):
    to_status: str = Field(min_length=1, max_length=32)
    note: str | None = Field(default=None, max_length=500)


def _case_out(c: Any) -> dict[str, Any]:
    from app.modules.ai_tool.decision.lifecycle import allowed_next

    return {
        "id": c.id,
        "title": c.title,
        "source_type": c.source_type,
        "source_ref": c.source_ref,
        "status": c.status,
        "allowed_next": allowed_next(c.status),
        "history": list(c.history_json or []),
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


@router.get("/decision-cases")
async def list_decision_cases(
    limit: int = Query(default=50, ge=1, le=200),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
) -> dict[str, Any]:
    if not is_ai_decision_lifecycle_v1_enabled(tenant.feature_flags):
        raise _not_found()
    from app.modules.ai_tool.decision.lifecycle import list_cases

    await _context(db, tenant, user)
    return {"cases": [_case_out(c) for c in await list_cases(db, tenant_id=tenant.id, limit=limit)]}


@router.post("/decision-cases", status_code=201)
async def create_decision_case(
    body: DecisionCaseCreate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
) -> dict[str, Any]:
    if not is_ai_decision_lifecycle_v1_enabled(tenant.feature_flags):
        raise _not_found()
    from app.modules.ai_tool.decision.lifecycle import create_case

    await _context(db, tenant, user)
    case = await create_case(
        db, tenant_id=tenant.id, user_id=user.id, title=body.title, source_type=body.source_type, source_ref=body.source_ref
    )
    await db.commit()
    return _case_out(case)


@router.post("/decision-cases/{case_id}/transition")
async def transition_decision_case(
    body: DecisionCaseTransition,
    case_id: int = Path(ge=1),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
) -> dict[str, Any]:
    if not is_ai_decision_lifecycle_v1_enabled(tenant.feature_flags):
        raise _not_found()
    from app.modules.ai_tool.decision.lifecycle import LifecycleError, transition_case
    from app.modules.ai_tool.decision.sec08 import MakerCheckerError

    await _context(db, tenant, user)
    target = body.to_status.strip().upper()
    if target in {"APPROVED", "REJECTED"}:
        await assert_manager_role_only(db, user, tenant.id)
    try:
        case = await transition_case(
            db, tenant_id=tenant.id, case_id=case_id, actor_user_id=user.id, target=target, note=body.note
        )
    except MakerCheckerError as exc:
        await safe_async_session_rollback(db)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except LifecycleError as exc:
        await safe_async_session_rollback(db)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if case is None:
        raise _not_found()
    await db.commit()
    return _case_out(case)


@router.get("/token-invoice")
async def token_invoice(
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    format: str = Query(default="json", pattern="^(json|csv)$"),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    if not is_ai_token_invoice_v1_enabled(tenant.feature_flags):
        raise _not_found()
    from app.modules.ai_tool.billing.token_invoice import export_invoice, invoice_to_csv

    await _require_admin(db, tenant, user)
    invoice = await export_invoice(db, tenant.id, year, month)
    if format == "csv":
        return Response(
            content=invoice_to_csv(invoice),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="ai-usage-{year:04d}-{month:02d}.csv"'},
        )
    return invoice


@router.get("/ops/summary")
async def ops_summary(
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
) -> dict[str, Any]:
    if not is_ai_token_invoice_v1_enabled(tenant.feature_flags):
        raise _not_found()
    from app.modules.ai_tool.billing.token_invoice import ops_summary as _summary
    from app.modules.ai_tool.ops.circuit_breaker import breaker_enabled, breaker_is_open
    from app.modules.ai_tool.ops.offline import offline_ai_ready

    await _require_admin(db, tenant, user)
    out = await _summary(db, tenant.id, year, month)
    out["circuit_breaker"] = {"enabled": breaker_enabled(), "open": await breaker_is_open(tenant.id)}
    out["offline"] = offline_ai_ready()
    return out
