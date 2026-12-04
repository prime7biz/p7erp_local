"""Per-tenant Gemini budget checks and usage logging (async)."""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.ai_pricing import clamp_tokens, estimate_cost_usd, parse_price_table
from app.config import get_settings
from app.models import AiUsageLog, PlatformSettings, TenantAiBudget

logger = logging.getLogger(__name__)


async def is_platform_ai_kill_switch_on(db: AsyncSession) -> bool:
    row = await db.get(PlatformSettings, 1)
    return bool(row and row.gemini_kill_switch)


async def is_gemini_killed(db: AsyncSession) -> bool:
    """True when platform kill-switch is on or Gemini is disabled in env."""
    if await is_platform_ai_kill_switch_on(db):
        return True
    return not get_settings().gemini_enabled


async def get_or_create_tenant_budget(db: AsyncSession, tenant_id: int) -> TenantAiBudget:
    row = await db.get(TenantAiBudget, tenant_id)
    if row:
        return row
    row = TenantAiBudget(tenant_id=tenant_id)
    db.add(row)
    await db.flush()
    return row


async def _tenant_token_and_cost_budget_allows(db: AsyncSession, tenant_id: int) -> bool:
    b = await get_or_create_tenant_budget(db, tenant_id)
    if b.is_throttled:
        return False
    if b.monthly_token_limit and b.monthly_token_limit > 0:
        if b.current_month_tokens >= b.monthly_token_limit:
            logger.warning("Tenant %s AI token budget exhausted", tenant_id)
            b.is_throttled = True
            b.throttled_at = datetime.utcnow()
            await db.flush()
            return False
    if b.monthly_cost_limit_usd and b.monthly_cost_limit_usd > 0:
        if b.current_month_cost_usd >= b.monthly_cost_limit_usd:
            b.is_throttled = True
            b.throttled_at = datetime.utcnow()
            await db.flush()
            return False
    return True


async def allow_gemini_for_tenant(db: AsyncSession, tenant_id: int) -> bool:
    """Return False if kill switch, env disabled, global monthly cap (file), or tenant throttled."""
    if not get_settings().gemini_enabled:
        return False
    if await is_platform_ai_kill_switch_on(db):
        return False
    from app.common.gemini_budget import allow_gemini_call

    if not allow_gemini_call():
        return False
    return await _tenant_token_and_cost_budget_allows(db, tenant_id)


async def allow_openrouter_tenant_text(db: AsyncSession, tenant_id: int) -> bool:
    """Budget gate for OpenRouter-backed tenant text (generate_text_for_tenant) without requiring Gemini."""
    from app.common.gemini_budget import allow_gemini_call
    from app.modules.ai_tool.llm_provider.openrouter_provider import openrouter_is_configured

    s = get_settings()
    if not getattr(s, "openrouter_tenant_text_enabled", False):
        return False
    if not openrouter_is_configured():
        return False
    if await is_platform_ai_kill_switch_on(db):
        return False
    if not allow_gemini_call():
        return False
    return await _tenant_token_and_cost_budget_allows(db, tenant_id)


def agent_run_cost_usd(model: str | None, prompt_tokens: int | None, completion_tokens: int | None):
    """P0-5: estimated USD for one agent run (None when no tokens were reported). Pure; no DB."""
    if not prompt_tokens and not completion_tokens:
        return None, None
    cost, source = estimate_cost_usd(
        model,
        prompt_tokens,
        completion_tokens,
        None,
        price_table=parse_price_table(get_settings().ai_model_prices_json),
    )
    return cost, source


async def allow_agent_run_for_tenant(db: AsyncSession, tenant_id: int) -> bool:
    """Budget gate for one agent run when ai_agent_budget_charge_v1 is ON. Fails closed.

    Checks the platform AI kill switch and the tenant's monthly token / cost cap (same counters the other
    AI paths use). The check runs once at the start of a run; a run that is already going is not cut off.
    """
    if await is_platform_ai_kill_switch_on(db):
        return False
    return await _tenant_token_and_cost_budget_allows(db, tenant_id)


async def record_agent_usage_log(
    db: AsyncSession,
    *,
    tenant_id: int,
    user_id: int | None,
    model: str | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    charge_budget: bool = False,
    failed: bool = False,
) -> None:
    """P0-5: write one usage-log row for an agent run so the per-tenant usage report includes it.

    ``failed=True`` (R1-6): the run did not answer, so it is stored as non-billable (cost 0 and
    ``non_billable:`` feature prefix, see ``ai_tool/usage_class.py``).

    ``charge_budget=False`` (default, flag ai_agent_budget_charge_v1 OFF): the monthly token / cost
    counters are NOT changed. ``charge_budget=True``: the same tokens and cost are added to the tenant's
    monthly counters, like the other AI paths.
    """
    cost, _source = agent_run_cost_usd(model, prompt_tokens, completion_tokens)
    if cost is None:
        return
    from app.modules.ai_tool.usage_class import usage_feature_label

    feature_label = usage_feature_label("ai_agent", failed=failed)
    if failed:
        cost = Decimal("0")
    pt = clamp_tokens(prompt_tokens)
    ct = clamp_tokens(completion_tokens)
    # Savepoint only: a failed usage write must never abort the agent answer that was just saved.
    try:
        async with db.begin_nested():
            db.add(
                AiUsageLog(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    provider="openrouter",
                    model=model[:64] if model else None,
                    feature=feature_label,
                    prompt_tokens=pt,
                    completion_tokens=ct,
                    total_tokens=pt + ct,
                    estimated_cost_usd=cost,
                )
            )
            if charge_budget:
                await get_or_create_tenant_budget(db, tenant_id)
                # Atomic SQL increment (not a Python read-modify-write), so concurrent runs cannot lose updates.
                await db.execute(
                    update(TenantAiBudget)
                    .where(TenantAiBudget.tenant_id == tenant_id)
                    .values(
                        current_month_tokens=TenantAiBudget.current_month_tokens + (pt + ct),
                        current_month_cost_usd=TenantAiBudget.current_month_cost_usd + cost,
                        updated_at=datetime.utcnow(),
                    )
                    .execution_options(synchronize_session=False)
                )
            await db.flush()
    except Exception:  # noqa: BLE001 - telemetry must never break the answer
        logger.warning("ai_agent_usage_log_failed tenant_id=%s", tenant_id, exc_info=False)


async def record_gemini_usage(
    db: AsyncSession,
    *,
    tenant_id: int,
    user_id: int | None,
    model: str | None,
    feature: str | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    total_tokens: int | None,
    provider: str = "gemini",
) -> None:
    tt = total_tokens
    if tt is None and prompt_tokens is not None and completion_tokens is not None:
        tt = prompt_tokens + completion_tokens
    est = None
    if tt is not None:
        # P0-5: per-model input/output prices when configured; otherwise the legacy flat estimate.
        est, _source = estimate_cost_usd(
            model,
            prompt_tokens,
            completion_tokens,
            tt,
            price_table=parse_price_table(get_settings().ai_model_prices_json),
        )
    db.add(
        AiUsageLog(
            tenant_id=tenant_id,
            user_id=user_id,
            provider=(provider or "gemini")[:32],
            model=model[:64] if model else None,
            feature=feature,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=tt,
            estimated_cost_usd=est,
        )
    )
    b = await get_or_create_tenant_budget(db, tenant_id)
    if tt:
        b.current_month_tokens = int(getattr(b, "current_month_tokens", 0) or 0) + int(tt)
    if est:
        b.current_month_cost_usd = Decimal(b.current_month_cost_usd or 0) + est
    b.updated_at = datetime.utcnow()
    await db.flush()
