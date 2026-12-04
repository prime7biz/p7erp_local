from __future__ import annotations

import asyncio
import json
from datetime import date, datetime
from time import perf_counter
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.gemini_tenant_budget import (
    agent_run_cost_usd,
    allow_agent_run_for_tenant,
    record_agent_usage_log,
)
from app.common.tenant_feature_keys import is_ai_agent_budget_charge_enabled
from app.config import get_settings
from app.database import safe_async_session_rollback
from app.models import Tenant, User
from app.models.ai_tool import (
    AiActionRun,
    AiAnomalyEvent,
    AiApprovalArtifact,
    AiFeedback,
    AiForecastRun,
    AiMessage,
    AiReportRun,
    AiSession,
    AiSystemTask,
)
from app.modules.ai_tool import audit, repository
from app.modules.ai_tool.agent.catalog import AgentContext
from app.modules.ai_tool.agent.history import load_recent_history
from app.modules.ai_tool.agent.loop import AgentOutcome, agent_mode_ready, run_agent
from app.modules.ai_tool.artifacts import service as approval_artifact_service
from app.modules.ai_tool.automation import confirm_and_execute_action, propose_action
from app.modules.ai_tool.anomaly import generate_anomaly_insights
from app.modules.ai_tool.authz import ensure_tenant_access, has_tool_permission, require_ai_access
from app.modules.ai_tool.policy_eval import evaluate_ai_safety_for_user
from app.modules.ai_tool.provenance import build_response_envelope
from app.modules.ai_tool.tracing import RequestTracer
from app.modules.ai_tool.forecasting import (
    build_forecast_tool_result,
    execute_forecast_request,
    list_forecast_templates as list_forecast_template_dicts,
)
from app.modules.ai_tool.guardrails import (
    build_policy_metadata,
    call_with_timeout,
    record_circuit_failure,
    record_circuit_success,
    screen_prompt,
    should_block_circuit,
)
from app.modules.ai_tool.intents import detect_intent
from app.modules.ai_tool.llm_provider import get_llm_provider, get_paid_llm_provider, get_response_llm_provider
from app.modules.ai_tool.llm_provider.openrouter_provider import OpenRouterLlmProvider, openrouter_is_configured
from app.modules.ai_tool.llm_provider.ollama_provider import OllamaLlmProvider, TRIAGE_SYSTEM_PROMPT
from app.modules.ai_tool.llm_provider.paid_provider import PaidLlmProvider
from app.modules.ai_tool.llm_provider.stub_provider import StubLlmProvider
from app.modules.ai_tool.llm_provider.vllm_provider import VllmLlmProvider
from app.modules.ai_tool.knowledge import (
    build_knowledge_tool_payload,
    deactivate_tenant_knowledge_document as deactivate_tenant_knowledge_document_core,
    list_knowledge_documents as list_knowledge_documents_core,
    query_knowledge,
    upload_tenant_knowledge_document as upload_tenant_knowledge_document_core,
)
from app.modules.ai_tool.reporting import build_report_tool_result, execute_report_request
from app.modules.ai_tool.schemas import (
    AiChatResponse,
    AiActionRunResponse,
    AiAnomalyEventResponse,
    AiAnomalyGenerateResponse,
    AiOpsOverviewResponse,
    AiForecastRunResponse,
    AiKnowledgeDocumentResponse,
    AiKnowledgeQueryResponse,
    AiKnowledgeUploadResponse,
    AiMessageResponse,
    AiQuickAction,
    AiQuickActionsResponse,
    AiReportRunResponse,
    AiSessionResponse,
    AiApprovalArtifactCommitResult,
    AiApprovalArtifactResponse,
    AiApprovalArtifactReviewRequest,
    AiApprovalArtifactRollbackRequest,
    AiFeedbackResponse,
    AiFeedbackSubmitRequest,
    AiSystemTaskCreateRequest,
    AiSystemTaskResponse,
    AiToolInvocationResult,
    AiForecastSummaryResponse,
    AiForecastSummaryFailure,
    AiForecastTemplateInfo,
    AiCitation,
    AiScreenContextIn,
    EscalationPayload,
)
from app.modules.ai_tool.screen_context import ScreenContext, resolve_screen_context
from app.modules.ai_tool.router_engine.composer import merge_route_metadata
from app.modules.ai_tool.router_engine.hybrid_router import HybridRouter
from app.modules.ai_tool.tool_registry import select_tools
from app.modules.ai_tool.triage import infer_tool_from_prompt, normalize_paid_mcp_tool_name, parse_ollama_response
from app.modules.ai_tool.tenant_ai_context import build_tenant_system_prompt_line
from app.modules.ai_tool.llm_provider.prompt_sanitizer import redact_pii_for_external_provider


AUTO_ESCALATION_INTENTS = frozenset({"report_request", "analysis_request", "forecast_request"})
# After a failed agent attempt this long, the legacy fallback skips its own LLM calls so the request
# still finishes inside the 60s proxy timeout.
AGENT_FAST_FALLBACK_AFTER_SECONDS = 15.0


def _escalation_tool_for_auto_intent(intent: str, prompt: str) -> str:
    mapped = infer_tool_from_prompt(prompt)
    if mapped:
        return mapped
    if intent == "forecast_request":
        return "generate_forecast"
    return "analyze_structured_metrics"


def _normalize_prompt(prompt: str) -> str:
    text = prompt.strip()
    if not text:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Prompt cannot be empty")
    return text


def _safe_prompt_excerpt(prompt: str, limit: int = 220) -> str:
    text = " ".join(prompt.split())
    if len(text) > limit:
        return text[:limit] + "..."
    return text


def _token_hint(row: AiActionRun) -> str | None:
    if row.status != "PROPOSED":
        return None
    if row.confirmation_token_last4:
        return f"****{row.confirmation_token_last4}"
    return None


async def _ensure_session_access(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    session_id: int | None,
    request_id: str | None,
    action: str,
) -> AiSession | None:
    if session_id is None:
        return None
    session = await repository.get_session(db, tenant_id=tenant.id, session_id=session_id)
    if not session or session.user_id != user.id:
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            # Keep DB integrity when requested session id does not exist.
            session_id=None,
            action=action,
            severity="WARN",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.session",
            details=f"Invalid session access (requested_session_id={session_id})",
            decision="deny",
            reason_code="SESSION_ACCESS_DENIED",
            error_category="authorization",
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return session


def _session_to_schema(row: AiSession) -> AiSessionResponse:
    return AiSessionResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        session_code=row.session_code,
        title=row.title,
        status=row.status,
        provider=row.provider,
        model_name=row.model_name,
        last_message_at=row.last_message_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _message_to_schema(row: AiMessage) -> AiMessageResponse:
    return AiMessageResponse(
        id=row.id,
        session_id=row.session_id,
        role=row.role,  # type: ignore[arg-type]
        content=row.content,
        content_json=row.content_json,
        created_at=row.created_at,
    )


def _report_to_schema(row: AiReportRun) -> AiReportRunResponse:
    return AiReportRunResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        session_id=row.session_id,
        request_id=row.request_id,
        report_code=row.report_code,
        report_name=row.report_name,
        status=row.status,
        source_modules=list(row.source_modules or []),
        parameters_json=row.parameters_json or {},
        result_json=row.result_json or {},
        narrative_summary=row.narrative_summary,
        created_at=row.created_at,
        completed_at=row.completed_at,
    )


def _forecast_to_schema(row: AiForecastRun) -> AiForecastRunResponse:
    return AiForecastRunResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        session_id=row.session_id,
        request_id=row.request_id,
        forecast_code=row.forecast_code,
        forecast_name=row.forecast_name,
        status=row.status,
        source_modules=list(row.source_modules or []),
        assumptions_json=row.assumptions_json or {},
        parameters_json=row.parameters_json or {},
        result_json=row.result_json or {},
        confidence_score=row.confidence_score,
        narrative_explanation=row.narrative_explanation,
        created_at=row.created_at,
        completed_at=row.completed_at,
        model_version=getattr(row, "model_version", None),
        model_type=getattr(row, "model_type", None),
        quality_metrics=getattr(row, "quality_metrics", None),
        expires_at=getattr(row, "expires_at", None),
        celery_task_id=getattr(row, "celery_task_id", None),
    )


def _action_to_schema(row: AiActionRun) -> AiActionRunResponse:
    token = getattr(row, "_plain_confirmation_token", None) if row.status == "PROPOSED" else None
    return AiActionRunResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        session_id=row.session_id,
        message_id=row.message_id,
        request_id=row.request_id,
        action_key=row.action_key,
        status=row.status,
        requires_confirmation=row.requires_confirmation,
        confirmation_token=token,
        confirmation_token_hint=_token_hint(row),
        risk_level=row.risk_level,
        prompt_text=row.prompt_text,
        preview_text=row.preview_text,
        input_json=row.input_json or {},
        output_json=row.output_json or {},
        error_text=row.error_text,
        created_at=row.created_at,
        confirmed_at=row.confirmed_at,
        executed_at=row.executed_at,
    )


def _anomaly_to_schema(row: AiAnomalyEvent) -> AiAnomalyEventResponse:
    return AiAnomalyEventResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        session_id=row.session_id,
        request_id=row.request_id,
        source_area=row.source_area,
        rule_code=row.rule_code,
        severity=row.severity,
        title=row.title,
        explanation=row.explanation,
        metrics_json=row.metrics_json or {},
        dimensions_json=row.dimensions_json or {},
        created_at=row.created_at,
    )


def _is_anomaly_prompt(prompt: str) -> bool:
    text = prompt.lower()
    anomaly_keys = {
        "anomaly",
        "risk",
        "margin issue",
        "bottleneck",
        "deviation",
        "exception",
        "alert",
        "trend break",
    }
    return any(k in text for k in anomaly_keys)


def format_sse(event: str, data: dict[str, Any]) -> str:
    """One SSE event block (event name + JSON data)."""
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def chunk_text_for_sse(text: str, *, size: int = 48) -> list[str]:
    """Split finished assistant text into small chunks for perceived streaming."""
    if not text:
        return []
    step = max(8, int(size))
    return [text[i : i + step] for i in range(0, len(text), step)]


def _assistant_text(results: list[AiToolInvocationResult], intent: str, blocked: bool) -> str:
    if blocked:
        return "I blocked this request because it is outside the allowed safe scope. Please ask for summary, search, report, or forecast."
    if not results:
        if intent == "search_query":
            return (
                "I could not safely map this search request. Try clearer prompts like: "
                "'show delayed orders', 'pending approvals above 10', 'inventory shortages', "
                "'buyer-wise order status', 'repeated late vendors', or 'production issues'."
            )
        return "I could not identify a safe tool for this request. Please try dashboard summary, pending approvals, order search, inventory, production, or finance summary."
    top = results[0]
    if top.status == "FAILED":
        return "I could not complete the request due to a tool error. Please try again or simplify the query."
    if intent == "help_request":
        return top.summary
    if intent == "forecast_request":
        return top.summary
    if intent == "action_request":
        return top.summary
    return top.summary


async def _assistant_text_with_llm(
    user_prompt: str,
    tool_results: list[AiToolInvocationResult],
    intent: str,
    blocked: bool,
    *,
    tenant: Tenant | None = None,
    screen_ctx: ScreenContext | None = None,
    on_llm_delta: Any | None = None,
) -> str:
    """Rule-based reply, optionally rewritten by OpenRouter or local Ollama for natural language.

    ``on_llm_delta`` (optional async callable of one str) receives live OpenRouter tokens
    when the stream path is active. Non-stream callers pass None and behaviour is unchanged.
    """
    from app.common.tenant_feature_keys import is_ai_chat_response_cache_v1_enabled
    from app.modules.ai_tool.response_cache import (
        chat_rewrite_cache_key,
        get_cached_chat_rewrite,
        set_cached_chat_rewrite,
    )

    base = _assistant_text(tool_results, intent, blocked)
    if screen_ctx is not None and not tool_results and not blocked:
        base = f"{base}\n\nOn this screen — {screen_ctx.summary_line()}."
    provider = get_response_llm_provider()
    if isinstance(provider, StubLlmProvider):
        return base
    payload: dict[str, Any] = {
        "user_prompt": user_prompt,
        "draft_reply": base,
        "tool_results": [x.model_dump() for x in tool_results],
    }
    if screen_ctx is not None:
        payload["screen_context"] = {"record": screen_ctx.label, "facts": screen_ctx.facts}

    # P2-11 / I6: reuse an identical rewrite for this tenant (never agent answers; this path is legacy only).
    cache_on = (
        tenant is not None
        and is_ai_chat_response_cache_v1_enabled(tenant.feature_flags)
        and int(get_settings().ai_chat_response_cache_ttl_seconds or 0) > 0
    )
    cache_key = chat_rewrite_cache_key(tenant.id, payload) if cache_on and tenant is not None else None
    if cache_key is not None:
        cached = await get_cached_chat_rewrite(cache_key)
        if cached:
            return cached

    llm_prompt = (
        "You are a helpful assistant for a garment manufacturing ERP (P7 ERP). "
        "Use the draft_reply and tool_results to produce a clear, professional answer for the user. "
        "If screen_context is present, the user is viewing that record: treat 'this', 'here' or 'it' as that record. "
        "Stay under 250 words. Do not invent numbers or facts not present in the data.\n\n"
        f"{json.dumps(payload, default=str)[:14000]}"
    )
    if isinstance(provider, OpenRouterLlmProvider):
        llm_prompt = redact_pii_for_external_provider(llm_prompt)
        if tenant is not None:
            llm_prompt = f"{build_tenant_system_prompt_line(tenant)}\n\n{llm_prompt}"
    settings = get_settings()

    # Live token path (stream route only): OpenRouter stream=True deltas.
    if on_llm_delta is not None and isinstance(provider, OpenRouterLlmProvider):
        from app.modules.ai_tool.llm_provider.openrouter_client import openrouter_chat_completion_stream

        parts: list[str] = []
        try:
            async def _consume() -> str:
                async for delta in openrouter_chat_completion_stream(
                    messages=[{"role": "user", "content": llm_prompt}],
                    log_context={"feature": "chat_rewrite_stream"},
                ):
                    parts.append(delta)
                    maybe = on_llm_delta(delta)
                    if asyncio.iscoroutine(maybe):
                        await maybe
                return "".join(parts).strip()

            text = await asyncio.wait_for(
                _consume(),
                timeout=float(max(5, settings.ai_timeout_chat_seconds)),
            )
            if text and len(text) > 15 and "unavailable" not in text.lower():
                if cache_key is not None:
                    await set_cached_chat_rewrite(
                        cache_key, text, int(settings.ai_chat_response_cache_ttl_seconds)
                    )
                return text
        except (TimeoutError, asyncio.CancelledError):
            pass
        except Exception:
            pass
        return base

    try:
        out = await asyncio.wait_for(
            provider.generate(llm_prompt),
            timeout=float(max(5, settings.ai_timeout_chat_seconds)),
        )
        if out and len(str(out).strip()) > 15 and "unavailable" not in str(out).lower():
            text = str(out).strip()
            if cache_key is not None:
                await set_cached_chat_rewrite(
                    cache_key, text, int(settings.ai_chat_response_cache_ttl_seconds)
                )
            return text
    except (TimeoutError, asyncio.CancelledError):
        pass
    except Exception:
        pass
    return base


async def _run_tier1_triage(prompt: str, *, tenant: Tenant | None = None) -> tuple[str, EscalationPayload | None]:
    """
    Run local gatekeeper triage.

    Returns:
    - assistant text for normal local response
    - escalation payload when paid tier approval is required
    """
    settings = get_settings()
    if not openrouter_is_configured() and not settings.ollama_enabled:
        return "", None
    provider = get_llm_provider()
    if isinstance(provider, StubLlmProvider):
        return "", None
    if isinstance(provider, (OllamaLlmProvider, VllmLlmProvider)):
        raw = await provider.generate(prompt)
    elif isinstance(provider, OpenRouterLlmProvider):
        user_part = redact_pii_for_external_provider(prompt.strip())
        prefix = f"{build_tenant_system_prompt_line(tenant)}\n\n" if tenant is not None else ""
        triage_prompt = f"{prefix}{TRIAGE_SYSTEM_PROMPT}\n\nUser message:\n{user_part}"
        raw = await provider.generate(triage_prompt)
    else:
        raw = await provider.generate(prompt)
    low = (raw or "").lower()
    if "local ai is unavailable" in low:
        return "", None
    if "ai is unavailable" in low and "openrouter" in low:
        return "", None
    triage = parse_ollama_response(raw, prompt=prompt)
    if triage.tier == "escalate":
        return (
            "",
            EscalationPayload(
                tool_required=(triage.tool_required or infer_tool_from_prompt(prompt) or "mcp_tool_required"),
                reason=triage.escalation_reason or "This request needs advanced paid processing.",
            ),
        )
    return (triage.local_answer or "").strip(), None


def default_quick_actions() -> AiQuickActionsResponse:
    return AiQuickActionsResponse(
        items=[
            AiQuickAction(
                key="dashboard_summary",
                label="Summarize dashboard",
                prompt="Summarize dashboard",
                source_area="dashboard",
            ),
            AiQuickAction(
                key="pending_approvals",
                label="Show pending approvals",
                prompt="Show pending approvals",
                source_area="workflow",
            ),
            AiQuickAction(
                key="search_delayed_orders",
                label="Search delayed orders",
                prompt="Search delayed orders",
                source_area="orders",
            ),
            AiQuickAction(
                key="buyer_wise_order_status",
                label="Buyer-wise order status",
                prompt="Show buyer-wise order status",
                source_area="orders",
            ),
            AiQuickAction(
                key="pending_approvals_threshold",
                label="Pending approvals above 10",
                prompt="Find pending approvals above 10",
                source_area="workflow",
            ),
            AiQuickAction(
                key="inventory_snapshot",
                label="Inventory snapshot",
                prompt="Inventory snapshot",
                source_area="inventory",
            ),
            AiQuickAction(
                key="inventory_shortages",
                label="Inventory shortages",
                prompt="Search inventory shortages",
                source_area="inventory",
            ),
            AiQuickAction(
                key="production_summary",
                label="Production summary",
                prompt="Production summary",
                source_area="manufacturing",
            ),
            AiQuickAction(
                key="production_issues",
                label="Production issues",
                prompt="Summarize production issues",
                source_area="manufacturing",
            ),
            AiQuickAction(
                key="late_vendors",
                label="Repeated late vendors",
                prompt="Show repeated late vendors",
                source_area="inventory",
            ),
            AiQuickAction(
                key="monthly_production_report",
                label="Generate monthly production summary",
                prompt="Generate monthly production summary",
                source_area="reports",
            ),
            AiQuickAction(
                key="executive_kpi_report",
                label="Executive dashboard KPI summary",
                prompt="Generate executive summary for dashboard KPIs",
                source_area="reports",
            ),
            AiQuickAction(
                key="cash_flow_forecast",
                label="Cash flow projection",
                prompt="Generate cash flow projection",
                source_area="forecast",
            ),
            AiQuickAction(
                key="inventory_shortage_forecast",
                label="Inventory shortage forecast",
                prompt="Generate inventory shortage forecast",
                source_area="forecast",
            ),
            AiQuickAction(
                key="production_output_forecast",
                label="Production output forecast",
                prompt="Generate production output forecast",
                source_area="forecast",
            ),
            AiQuickAction(
                key="shipment_delay_risk",
                label="Shipment delay risk projection",
                prompt="Generate shipment delay risk projection",
                source_area="forecast",
            ),
            AiQuickAction(
                key="receivable_risk",
                label="Receivable risk outlook",
                prompt="Generate receivable risk outlook",
                source_area="forecast",
            ),
            AiQuickAction(
                key="capacity_shortfall",
                label="Capacity shortfall projection",
                prompt="Generate capacity shortfall projection",
                source_area="forecast",
            ),
            AiQuickAction(
                key="finance_summary",
                label="Finance summary",
                prompt="Finance summary",
                source_area="finance",
            ),
            AiQuickAction(
                key="help_order_sop",
                label="Ask: order lifecycle SOP",
                prompt="Explain order lifecycle SOP and controls",
                source_area="knowledge",
            ),
            AiQuickAction(
                key="help_compliance_policy",
                label="Ask: compliance policy",
                prompt="What compliance policy applies to AI-assisted approvals?",
                source_area="knowledge",
            ),
            AiQuickAction(
                key="draft_followup_action",
                label="Draft follow-up action",
                prompt="Create follow-up reminder for order 123",
                source_area="automation",
            ),
            AiQuickAction(
                key="draft_message_action",
                label="Draft message/email",
                prompt="Draft a reminder email for delayed shipment",
                source_area="automation",
            ),
            AiQuickAction(
                key="anomaly_summary",
                label="Generate anomaly summary",
                prompt="Generate anomaly summary and top business risks",
                source_area="insights",
            ),
        ]
    )


async def list_report_runs(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    limit: int,
) -> list[AiReportRunResponse]:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    rows = await repository.list_report_runs(db, tenant_id=tenant.id, user_id=user.id, limit=limit)
    return [_report_to_schema(row) for row in rows]


async def list_forecast_runs(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    limit: int,
    offset: int = 0,
    forecast_code: str | None = None,
    statuses: list[str] | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    min_confidence: float | None = None,
) -> list[AiForecastRunResponse]:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    rows = await repository.list_forecast_runs(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        limit=limit,
        offset=offset,
        forecast_code=forecast_code,
        statuses=statuses,
        since=since,
        until=until,
        min_confidence=min_confidence,
    )
    return [_forecast_to_schema(row) for row in rows]


async def get_forecast_summary(
    db: AsyncSession, *, tenant: Tenant, user: User
) -> AiForecastSummaryResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    data = await repository.summarize_forecast_runs(db, tenant_id=tenant.id, user_id=user.id)
    return AiForecastSummaryResponse(
        total_runs=data["total_runs"],
        last_run_at=data["last_run_at"],
        avg_confidence=data["avg_confidence"],
        by_forecast_code=data["by_forecast_code"],
        by_status=data["by_status"],
        recent_failures=[AiForecastSummaryFailure(**f) for f in data["recent_failures"]],
    )


async def list_forecast_template_catalog(
    db: AsyncSession, *, tenant: Tenant, user: User
) -> list[AiForecastTemplateInfo]:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    return [AiForecastTemplateInfo(**t) for t in list_forecast_template_dicts()]


async def delete_forecast_run(
    db: AsyncSession, *, tenant: Tenant, user: User, run_id: int
) -> None:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    ok = await repository.delete_forecast_run(
        db, tenant_id=tenant.id, user_id=user.id, run_id=run_id
    )
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Forecast run not found")


async def get_forecast_run_by_id(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    run_id: int,
) -> AiForecastRunResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row = await repository.get_forecast_run(db, tenant_id=tenant.id, user_id=user.id, run_id=run_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Forecast run not found")
    return _forecast_to_schema(row)


async def list_knowledge_documents(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    limit: int,
) -> list[AiKnowledgeDocumentResponse]:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    return await list_knowledge_documents_core(db, tenant_id=tenant.id, user=user, limit=limit)


async def upload_tenant_knowledge_document(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    title: str,
    body: str,
    document_code: str | None,
    doc_type: str,
    source_area: str,
    version_tag: str | None,
    upload_source: str = "tenant_paste",
    source_filename: str | None = None,
) -> AiKnowledgeUploadResponse:
    from app.common.tenant_feature_keys import is_ai_tenant_knowledge_upload_v1_enabled

    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    if not is_ai_tenant_knowledge_upload_v1_enabled(tenant.feature_flags):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    result = await upload_tenant_knowledge_document_core(
        db,
        tenant_id=tenant.id,
        user=user,
        title=title,
        body=body,
        document_code=document_code,
        doc_type=doc_type,
        source_area=source_area,
        version_tag=version_tag,
        upload_source=upload_source,
        source_filename=source_filename,
    )
    await db.commit()
    # P2-13: background embedding (best-effort; keyword search already works from knowledge chunks).
    try:
        from app.workers.ai_embedding_worker import knowledge_embed_document

        knowledge_embed_document.delay(
            int(tenant.id),
            int(result.document.id),
            int(result.ingestion_job_id) if result.ingestion_job_id is not None else None,
        )
    except Exception:  # noqa: BLE001 - upload must succeed even if Celery is down
        import logging

        logging.getLogger(__name__).warning(
            "knowledge_embed_enqueue_failed tenant=%s document_id=%s",
            tenant.id,
            result.document.id,
            exc_info=True,
        )
    return result


async def upload_tenant_knowledge_file(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    filename: str | None,
    content_type: str | None,
    raw: bytes,
    title: str | None,
    doc_type: str,
    source_area: str,
    version_tag: str | None,
) -> AiKnowledgeUploadResponse:
    """P2-13: multipart .txt/.md/.pdf upload → same ingest path as paste (virus-scanned)."""
    from app.common.clamav_scan import clamav_scan_bytes
    from app.modules.ai_tool.knowledge import extract_plain_text_from_upload

    clamav_scan_bytes(raw, log_prefix="ai_knowledge_upload")
    text = extract_plain_text_from_upload(filename=filename, content_type=content_type, data=raw)
    stem = (filename or "Uploaded document").rsplit(".", 1)[0].strip() or "Uploaded document"
    return await upload_tenant_knowledge_document(
        db,
        tenant=tenant,
        user=user,
        title=(title or stem).strip() or stem,
        body=text,
        document_code=None,
        doc_type=doc_type,
        source_area=source_area,
        version_tag=version_tag,
        upload_source="tenant_file",
        source_filename=(filename or "")[:255] or None,
    )


async def deactivate_tenant_knowledge_document(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    document_id: int,
) -> AiKnowledgeDocumentResponse:
    from app.common.tenant_feature_keys import is_ai_tenant_knowledge_upload_v1_enabled

    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    if not is_ai_tenant_knowledge_upload_v1_enabled(tenant.feature_flags):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    result = await deactivate_tenant_knowledge_document_core(
        db, tenant_id=tenant.id, user=user, document_id=document_id
    )
    await db.commit()
    return result


async def get_ops_overview(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    period_hours: int,
) -> AiOpsOverviewResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    payload = await repository.ai_ops_overview(db, tenant_id=tenant.id, period_hours=period_hours)
    return AiOpsOverviewResponse(
        period_hours=period_hours,
        total_events=int(payload.get("total_events", 0)),
        blocked_events=int(payload.get("blocked_events", 0)),
        error_events=int(payload.get("error_events", 0)),
        avg_duration_ms=int(payload.get("avg_duration_ms", 0)),
        tool_success_rate=float(payload.get("tool_success_rate", 0.0)),
    )


async def list_action_runs(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    limit: int,
) -> list[AiActionRunResponse]:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    rows = await repository.list_action_runs(db, tenant_id=tenant.id, user_id=user.id, limit=limit)
    return [_action_to_schema(x) for x in rows]


async def list_anomaly_events(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    limit: int,
) -> list[AiAnomalyEventResponse]:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    rows = await repository.list_anomaly_events(db, tenant_id=tenant.id, user_id=user.id, limit=limit)
    allow_finance = await has_tool_permission(db, user, "ai.tools.finance.read")
    filtered = [x for x in rows if allow_finance or x.source_area != "finance"]
    return [_anomaly_to_schema(x) for x in filtered]


async def create_session(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    title: str | None,
) -> AiSessionResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row = await repository.create_session(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_code=f"AIS-{uuid4().hex[:12].upper()}",
        title=title.strip() if title else "New AI Session",
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=row.id,
        action="SESSION_CREATED",
        resource="ai.session",
    )
    return _session_to_schema(row)


async def list_user_sessions(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    limit: int,
    offset: int,
) -> list[AiSessionResponse]:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    rows = await repository.list_sessions(db, tenant_id=tenant.id, user_id=user.id, limit=limit, offset=offset)
    return [_session_to_schema(x) for x in rows]


async def list_session_messages(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    session_id: int,
) -> list[AiMessageResponse]:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    session = await repository.get_session(db, tenant_id=tenant.id, session_id=session_id)
    if not session or session.user_id != user.id:
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            # Keep DB integrity when requested session id does not exist.
            session_id=None,
            action="SESSION_ACCESS_BLOCKED",
            severity="WARN",
            resource="ai.session",
            details=f"Attempt to access another user's session (requested_session_id={session_id})",
            decision="deny",
            reason_code="SESSION_ACCESS_DENIED",
            error_category="authorization",
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    messages = await repository.list_messages(db, tenant_id=tenant.id, session_id=session_id)
    return [_message_to_schema(x) for x in messages]


async def _session_still_usable(db: AsyncSession) -> bool:
    """False when the transaction was aborted (then nothing else can be saved in this request)."""
    try:
        async with db.begin_nested():
            await db.execute(select(1))
        return True
    except Exception:
        return False


async def _finish_agent_response(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    session: AiSession,
    user_msg: AiMessage,
    request_id: str,
    intent_result: Any,
    outcome: AgentOutcome,
    screen_citations: list[AiCitation],
    tracer: RequestTracer,
    overall_start: float,
) -> AiChatResponse:
    """Save the agent's answer and build the same response shape as the standard pipeline."""
    seen = {c.href for c in screen_citations}
    citations = list(screen_citations)
    for c in outcome.citations:
        if c["href"] not in seen:
            seen.add(c["href"])
            citations.append(AiCitation(**c))
    elapsed_ms = int((perf_counter() - overall_start) * 1000)
    prov = build_response_envelope(
        answer=outcome.text,
        tool_results=outcome.tool_results,
        primary_route="agent",
        secondary_routes=[],
        total_latency_ms=elapsed_ms,
        model_used=outcome.model,
    )
    from app.modules.ai_tool.agent.suggestions import build_agent_suggestions

    suggestions = build_agent_suggestions(tenant=tenant, outcome=outcome, prompt=user_msg.content or "")
    ui_blocks: list[dict[str, Any]] = []
    for tr in outcome.tool_results:
        if tr.status != "SUCCESS" or not isinstance(tr.data, dict):
            continue
        blocks = tr.data.get("ui_blocks")
        if isinstance(blocks, list):
            for block in blocks:
                if isinstance(block, dict) and len(ui_blocks) < 12:
                    ui_blocks.append(block)
    content_json: dict[str, Any] = {
        "request_id": request_id,
        "mode": "agent",
        "intent": intent_result.intent,
        "confidence": intent_result.confidence,
        "tool_results": [x.model_dump() for x in outcome.tool_results],
        "blocked": False,
        "ambiguous_rejected": False,
        "primary_route": "agent",
        "suggest_premium": False,
        "provenance": prov,
        "trace_spans": tracer.to_json(),
        "citations": [c.model_dump() for c in citations],
        "agent": {
            "model": outcome.model,
            "steps": outcome.steps,
            "tool_calls": outcome.tool_calls,
        },
    }
    if ui_blocks:
        content_json["ui_blocks"] = ui_blocks
    if suggestions:
        content_json["suggestions"] = suggestions
    assistant_msg = await repository.create_message(
        db,
        tenant_id=tenant.id,
        session_id=session.id,
        sender_user_id=None,
        role="assistant",
        content=outcome.text,
        content_json=content_json,
    )
    await repository.touch_session_last_message(db, session=session)
    # P0-5: this function only saves agent answers, so every run gets a cost estimate and one usage-log row.
    agent_cost, _cost_source = agent_run_cost_usd(outcome.model, outcome.prompt_tokens, outcome.completion_tokens)
    await record_agent_usage_log(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        model=outcome.model,
        prompt_tokens=outcome.prompt_tokens,
        completion_tokens=outcome.completion_tokens,
        charge_budget=is_ai_agent_budget_charge_enabled(tenant.feature_flags),
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session.id,
        message_id=assistant_msg.id,
        action="RESPONSE_SENT",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.agent",
        details=outcome.text[:500],
        model_used=outcome.model,
        prompt_tokens=outcome.prompt_tokens or None,
        completion_tokens=outcome.completion_tokens or None,
        tools_called=[x.tool_name for x in outcome.tool_results],
        latency_ms=elapsed_ms,
        cost_estimate_usd=float(agent_cost) if agent_cost is not None else None,
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session.id,
        message_id=assistant_msg.id,
        action="REQUEST_COMPLETED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.request",
        details=f"Completed in {elapsed_ms}ms",
        details_json={
            "duration_ms": elapsed_ms,
            "intent": intent_result.intent,
            "mode": "agent",
            "tool_results_count": len(outcome.tool_results),
            "blocked": False,
            "spans": tracer.to_json(),
            **build_policy_metadata(decision="allow"),
        },
    )
    return AiChatResponse(
        session=_session_to_schema(session),
        user_message=_message_to_schema(user_msg),
        assistant_message=_message_to_schema(assistant_msg),
        detected_intent=intent_result.intent,
        confidence=intent_result.confidence,
        request_id=request_id,
        tool_results=outcome.tool_results,
        blocked=False,
        escalation=None,
        citations=citations,
    )


async def process_prompt(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    session_id: int,
    prompt: str,
    screen_context: AiScreenContextIn | None = None,
    on_llm_delta: Any | None = None,
    on_tool_progress: Any | None = None,
) -> AiChatResponse:
    """``on_tool_progress``: optional ``async (tool_name, summary) -> None`` called after each agent tool."""
    overall_start = perf_counter()
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    prompt = _normalize_prompt(prompt)
    screen_ctx: ScreenContext | None = None
    if screen_context is not None and screen_context.record_type:
        screen_ctx = await resolve_screen_context(
            db,
            tenant=tenant,
            user=user,
            record_type=screen_context.record_type,
            record_id=screen_context.record_id,
        )
    citations = [AiCitation(**screen_ctx.citation())] if screen_ctx else []
    session = await repository.get_session(db, tenant_id=tenant.id, session_id=session_id)
    if not session or session.user_id != user.id:
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            # Keep DB integrity when requested session id does not exist.
            session_id=None,
            action="PROMPT_BLOCKED",
            severity="WARN",
            resource="ai.session",
            details=f"Prompt blocked due to invalid session access (requested_session_id={session_id})",
            decision="deny",
            reason_code="SESSION_ACCESS_DENIED",
            error_category="authorization",
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    request_id = uuid4().hex
    tracer = RequestTracer()
    t_screen = tracer.now_ms()
    safe_prompt, block_reason = screen_prompt(prompt)
    tracer.span_end(
        "screen_prompt",
        t_screen,
        metadata={"safe": bool(safe_prompt), "reason": block_reason},
    )
    if not safe_prompt:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=block_reason or "Prompt failed safety screening.",
        )
    user_msg = await repository.create_message(
        db,
        tenant_id=tenant.id,
        session_id=session.id,
        sender_user_id=user.id,
        role="user",
        content=prompt,
        content_json={"request_id": request_id},
    )
    await repository.touch_session_last_message(db, session=session)
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session.id,
        message_id=user_msg.id,
        action="PROMPT_RECEIVED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.prompt",
        details=_safe_prompt_excerpt(prompt, limit=500),
    )
    if screen_ctx is not None:
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=session.id,
            message_id=user_msg.id,
            action="SCREEN_CONTEXT_ATTACHED",
            request_id=request_id,
            trace_id=request_id,
            resource=f"ai.context.{screen_ctx.record_type}",
            details=screen_ctx.label[:200],
            details_json={"record_type": screen_ctx.record_type, "record_id": screen_ctx.record_id},
        )

    # Commit the user turn before agent/parallel tools. Isolated tool sessions open a new
    # connection and cannot see an uncommitted ai_messages row (FK + RLS), which was causing
    # live chat to fail with "The assistant failed" when the model called 2+ tools.
    await db.commit()

    t_intent = tracer.now_ms()
    intent_result = detect_intent(prompt)
    tracer.span_end(
        "intent_detection",
        t_intent,
        metadata={"intent": intent_result.intent, "confidence": intent_result.confidence},
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session.id,
        message_id=user_msg.id,
        action="INTENT_DETECTED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.intent",
        details=intent_result.reason,
        details_json={"intent": intent_result.intent, "confidence": intent_result.confidence},
    )

    # Enterprise AI Phase 1: Metric Registry Instant Answer (0 LLM tokens) before agent/legacy paths.
    from app.modules.ai_tool.semantic import try_instant_answer

    instant = await try_instant_answer(
        db,
        tenant=tenant,
        user=user,
        session=session,
        user_msg=user_msg,
        prompt=prompt,
        request_id=request_id,
        intent_result=intent_result,
        screen_citations=citations,
        tracer=tracer,
        overall_start=overall_start,
    )
    if instant is not None:
        return instant

    agent_attempted = False
    # ai_agent_budget_charge_v1 ON: a tenant at its monthly AI cap gets no new agent run (legacy answer path).
    agent_budget_ok = True
    if agent_mode_ready(tenant) and is_ai_agent_budget_charge_enabled(tenant.feature_flags):
        agent_budget_ok = await allow_agent_run_for_tenant(db, tenant.id)
    if agent_mode_ready(tenant) and agent_budget_ok:
        agent_attempted = True
        t_agent = tracer.now_ms()
        agent_ctx = AgentContext(
            db=db,
            tenant=tenant,
            user=user,
            session_id=session.id,
            message_id=user_msg.id,
            request_id=request_id,
        )
        history = await load_recent_history(
            db, tenant_id=tenant.id, session_id=session.id, exclude_message_id=user_msg.id
        )
        agent_kwargs: dict[str, Any] = {}
        if on_tool_progress is not None:
            agent_kwargs["on_tool_progress"] = on_tool_progress
        outcome = await run_agent(
            agent_ctx, prompt=prompt, history=history, screen_ctx=screen_ctx, **agent_kwargs
        )
        agent_answered = bool(outcome is not None and getattr(outcome, "answered", True))
        tracer.span_end(
            "agent",
            t_agent,
            status="ok" if agent_answered else "error",
            metadata={
                "answered": agent_answered,
                "fail_reason": getattr(outcome, "fail_reason", None) if outcome is not None else None,
            },
        )
        if not agent_answered and not await _session_still_usable(db):
            await safe_async_session_rollback(db)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The AI assistant hit a database problem. Please send your question again.",
            )
        if agent_answered and outcome is not None:
            return await _finish_agent_response(
                db,
                tenant=tenant,
                user=user,
                session=session,
                user_msg=user_msg,
                request_id=request_id,
                intent_result=intent_result,
                outcome=outcome,
                screen_citations=citations,
                tracer=tracer,
                overall_start=overall_start,
            )
        # Wave 3: charge failed agent runs that already spent tokens (flag still gates the charge).
        if outcome is not None and (outcome.prompt_tokens or outcome.completion_tokens):
            await record_agent_usage_log(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                model=outcome.model,
                prompt_tokens=outcome.prompt_tokens,
                completion_tokens=outcome.completion_tokens,
                charge_budget=is_ai_agent_budget_charge_enabled(tenant.feature_flags),
                failed=True,
            )
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=session.id,
            message_id=user_msg.id,
            action="AGENT_FALLBACK",
            severity="WARN",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.agent",
            details="Agent mode could not answer; using the standard assistant.",
            details_json={
                "fail_reason": getattr(outcome, "fail_reason", None) if outcome is not None else None,
                "prompt_tokens": getattr(outcome, "prompt_tokens", 0) if outcome is not None else 0,
                "completion_tokens": getattr(outcome, "completion_tokens", 0) if outcome is not None else 0,
            },
        )
    # Shown in chat UI when agent mode tried and failed (timeout, busy, provider, or step limit).
    agent_fallback_reason = (
        "The advanced assistant could not finish in time, so a simpler answer was used."
        if agent_attempted
        else None
    )
    fast_fallback = agent_attempted and (perf_counter() - overall_start) > AGENT_FAST_FALLBACK_AFTER_SECONDS

    t_route = tracer.now_ms()
    route_decision = HybridRouter.route(intent_result=intent_result, prompt=prompt)
    tracer.span_end(
        "router_decision",
        t_route,
        metadata={
            "primary_route": route_decision.primary_route,
            "suggest_premium": route_decision.suggest_premium,
        },
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session.id,
        message_id=user_msg.id,
        action="ROUTE_DECISION",
        request_id=request_id,
        trace_id=request_id,
        route_selected=route_decision.primary_route,
        prompt_category=intent_result.intent,
        resource="ai.router",
        details=route_decision.reasoning,
        details_json={
            "primary_route": route_decision.primary_route,
            "secondary_routes": route_decision.secondary_routes,
            "suggest_premium": route_decision.suggest_premium,
            "premium_reason": route_decision.premium_reason,
            "estimated_cost_class": route_decision.estimated_cost_class,
            "estimated_latency_ms": route_decision.estimated_latency_ms,
        },
    )

    # Tier-1 gatekeeper: escalation always stops here for approval.
    # Inline tier-1 prose only for help/short prompts — otherwise dashboard/search/tools run
    # (see docs: tier-1 must not swallow summary/search queries).
    triage_text = ""
    escalation: EscalationPayload | None = None
    if route_decision.use_tier1_triage and not fast_fallback and agent_budget_ok:
        t_tier1 = tracer.now_ms()
        if intent_result.intent in AUTO_ESCALATION_INTENTS:
            escalation = EscalationPayload(
                tool_required=_escalation_tool_for_auto_intent(intent_result.intent, prompt),
                reason=(
                    "This report or extended analysis uses paid cloud processing with MCP tools. "
                    "Click Approve to continue."
                ),
            )
            triage_text = ""
            tracer.span_end(
                "llm:tier1",
                t_tier1,
                metadata={
                    "has_escalation": True,
                    "has_text": False,
                    "auto_escalation_intent": intent_result.intent,
                },
            )
        else:
            try:
                triage_text, escalation = await _run_tier1_triage(prompt, tenant=tenant)
            except Exception:
                triage_text, escalation = "", None
            tracer.span_end(
                "llm:tier1",
                t_tier1,
                metadata={"has_escalation": escalation is not None, "has_text": bool(triage_text)},
            )
    tier1_intents_inline_only = frozenset({"help_request", "unsupported_request"})
    tier1_return_now = escalation is not None or (
        bool(triage_text) and intent_result.intent in tier1_intents_inline_only
    )
    if tier1_return_now:
        assistant_content = triage_text or escalation.reason
        elapsed_ms = int((perf_counter() - overall_start) * 1000)
        prov = build_response_envelope(
            answer=assistant_content,
            tool_results=[],
            primary_route=route_decision.primary_route,
            secondary_routes=route_decision.secondary_routes,
            total_latency_ms=elapsed_ms,
            model_used="tier1",
        )
        assistant_meta = {
            "request_id": request_id,
            "intent": intent_result.intent,
            "confidence": intent_result.confidence,
            "tool_results": [],
            "blocked": False,
            "ambiguous_rejected": False,
            "primary_route": route_decision.primary_route,
            "suggest_premium": route_decision.suggest_premium,
            "provenance": prov,
            "trace_spans": tracer.to_json(),
            "citations": [c.model_dump() for c in citations],
        }
        if agent_fallback_reason:
            assistant_meta["fallback_reason"] = agent_fallback_reason
        if escalation is not None:
            assistant_meta["escalation_pending"] = True
            assistant_meta["tool_required"] = escalation.tool_required
            assistant_meta["reason"] = escalation.reason
        assistant_msg = await repository.create_message(
            db,
            tenant_id=tenant.id,
            session_id=session.id,
            sender_user_id=None,
            role="assistant",
            content=assistant_content,
            content_json=assistant_meta,
        )
        await repository.touch_session_last_message(db, session=session)
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=session.id,
            message_id=assistant_msg.id,
            action="TIER1_RESPONSE_SENT" if escalation is None else "ESCALATION_REQUESTED",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.gatekeeper",
            details=assistant_content[:500],
            details_json={"escalation": escalation.model_dump() if escalation else None},
        )
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=session.id,
            message_id=assistant_msg.id,
            action="REQUEST_COMPLETED",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.request",
            details=f"Completed in {elapsed_ms}ms",
            details_json={
                "duration_ms": elapsed_ms,
                "intent": intent_result.intent,
                "tool_results_count": 0,
                "blocked": False,
                "spans": tracer.to_json(),
                **build_policy_metadata(decision="allow"),
            },
        )
        return AiChatResponse(
            session=_session_to_schema(session),
            user_message=_message_to_schema(user_msg),
            assistant_message=_message_to_schema(assistant_msg),
            detected_intent=intent_result.intent,
            confidence=intent_result.confidence,
            request_id=request_id,
            tool_results=[],
            blocked=False,
            escalation=escalation,
            citations=citations,
        )

    blocked = intent_result.intent in {"unsupported_request"}
    tool_results: list[AiToolInvocationResult] = []
    selected_tools = [] if blocked else select_tools(intent_result.intent, prompt)
    if intent_result.intent == "report_request":
        # Report requests are handled by the dedicated report generator path in this phase.
        selected_tools = []
    ambiguous_rejected = False
    if not blocked:
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=session.id,
            message_id=user_msg.id,
            action="TOOLS_SELECTED",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.registry",
            details=f"Selected {len(selected_tools)} tool(s)",
            details_json={"tools": [x.name for x in selected_tools]},
        )
        if intent_result.intent == "search_query" and len(selected_tools) == 0:
            ambiguous_rejected = True
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                action="SEARCH_AMBIGUOUS_REJECTED",
                severity="WARN",
                request_id=request_id,
                trace_id=request_id,
                resource="ai.search",
                details="Search request was ambiguous for safe tool mapping",
                decision="deny",
                reason_code="SEARCH_AMBIGUOUS",
                error_category="validation",
            )

    if blocked:
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=session.id,
            message_id=user_msg.id,
            action="REQUEST_BLOCKED",
            severity="WARN",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.guard",
            details=f"Blocked intent: {intent_result.intent}",
            decision="deny",
            reason_code="INTENT_UNSUPPORTED",
            error_category="policy",
        )

    if intent_result.intent == "report_request" and not blocked:
        settings = get_settings()
        report_template, report_payload, report_narrative, report_error = await call_with_timeout(
            settings.ai_timeout_heavy_seconds,
            execute_report_request(
                db,
                tenant_id=tenant.id,
                user=user,
                prompt=prompt,
            ),
            error_message="Report generation timed out. Please retry with a narrower scope.",
        )
        if report_error:
            tool_results.append(
                AiToolInvocationResult(
                    tool_name="generate_report",
                    status="BLOCKED",
                    summary="Report generation blocked by policy.",
                    source_area="reports",
                    data={},
                    error=report_error,
                    reason_code="REPORT_POLICY_BLOCK",
                    error_category="policy",
                )
            )
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                action="REPORT_BLOCKED",
                severity="WARN",
                request_id=request_id,
                trace_id=request_id,
                resource="ai.report",
                details=report_error,
                decision="deny",
                reason_code="REPORT_POLICY_BLOCK",
                error_category="policy",
            )
        elif report_template and report_payload is not None and report_narrative is not None:
            report_run = await repository.create_report_run(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                request_id=request_id,
                report_code=report_template.report_code,
                report_name=report_template.report_name,
                source_modules=report_template.source_modules,
                parameters_json={"prompt": prompt},
            )
            await repository.complete_report_run(
                db,
                row=report_run,
                status="SUCCESS",
                narrative_summary=report_narrative,
                result_json=report_payload,
            )
            tool_result = build_report_tool_result(report_template, report_payload, report_narrative)
            tool_result.data["report_run_id"] = report_run.id
            tool_results.append(tool_result)
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                action="REPORT_GENERATED",
                request_id=request_id,
                trace_id=request_id,
                resource="ai.report",
                details=f"Generated report {report_template.report_code}",
                details_json={"report_run_id": report_run.id, "report_code": report_template.report_code},
            )

    if intent_result.intent == "forecast_request" and not blocked:
        settings = get_settings()
        forecast_template, forecast_payload, forecast_narrative, forecast_error = await call_with_timeout(
            settings.ai_timeout_heavy_seconds,
            execute_forecast_request(
                db,
                tenant_id=tenant.id,
                user=user,
                prompt=prompt,
                horizon_days=30,
                from_date=None,
                to_date=None,
            ),
            error_message="Forecast generation timed out. Please retry with a smaller date range.",
        )
        if forecast_error:
            tool_results.append(
                AiToolInvocationResult(
                    tool_name="generate_forecast",
                    status="BLOCKED",
                    summary="Forecast generation blocked by policy.",
                    source_area="forecast",
                    data={},
                    error=forecast_error,
                    reason_code="FORECAST_POLICY_BLOCK",
                    error_category="policy",
                )
            )
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                action="FORECAST_BLOCKED",
                severity="WARN",
                request_id=request_id,
                trace_id=request_id,
                resource="ai.forecast",
                details=forecast_error,
                decision="deny",
                reason_code="FORECAST_POLICY_BLOCK",
                error_category="policy",
            )
        elif forecast_template and forecast_payload is not None and forecast_narrative is not None:
            forecast_run = await repository.create_forecast_run(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                request_id=request_id,
                forecast_code=forecast_template.forecast_code,
                forecast_name=forecast_template.forecast_name,
                source_modules=forecast_template.source_modules,
                assumptions_json=forecast_payload.get("assumptions", {}),
                parameters_json={"prompt": prompt, "horizon_days": 30},
            )
            await repository.complete_forecast_run(
                db,
                row=forecast_run,
                status="SUCCESS",
                confidence_score=forecast_payload.get("confidence_score"),
                narrative_explanation=forecast_narrative,
                result_json=forecast_payload,
            )
            tool_result = build_forecast_tool_result(forecast_template, forecast_payload, forecast_narrative)
            tool_result.data["forecast_run_id"] = forecast_run.id
            tool_results.append(tool_result)
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                action="FORECAST_GENERATED",
                request_id=request_id,
                trace_id=request_id,
                resource="ai.forecast",
                details=f"Generated forecast {forecast_template.forecast_code}",
                details_json={"forecast_run_id": forecast_run.id, "forecast_code": forecast_template.forecast_code},
            )

    if intent_result.intent == "help_request" and not blocked:
        retrieval = await query_knowledge(
            db,
            tenant_id=tenant.id,
            user=user,
            query=prompt,
            top_k=5,
            request_id=request_id,
            session_id=session.id,
            message_id=user_msg.id,
        )
        tool_results.append(
            AiToolInvocationResult(
                tool_name="knowledge_retrieval",
                status="SUCCESS",
                summary=retrieval.answer,
                source_area="knowledge",
                data=build_knowledge_tool_payload(retrieval),
            )
        )

    if intent_result.intent == "action_request" and not blocked:
        rule, proposal, action_run = await propose_action(
            db,
            tenant_id=tenant.id,
            user=user,
            prompt=prompt,
            request_id=request_id,
            session_id=session.id,
            message_id=user_msg.id,
        )
        if proposal.blocked_reason:
            tool_results.append(
                AiToolInvocationResult(
                    tool_name="automation_guard",
                    status="BLOCKED",
                    summary=f"Action blocked: {proposal.blocked_reason}",
                    source_area="automation",
                    data={
                        "action_key": proposal.action_key,
                        "risk_level": proposal.risk_level,
                        "preview": proposal.preview_text,
                    },
                    error=proposal.blocked_reason,
                    reason_code="ACTION_POLICY_BLOCK",
                    error_category="policy",
                )
            )
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                action="ACTION_BLOCKED",
                severity="WARN",
                request_id=request_id,
                trace_id=request_id,
                resource="ai.automation",
                details=proposal.blocked_reason,
                decision="deny",
                reason_code="ACTION_POLICY_BLOCK",
                error_category="policy",
            )
        else:
            run_id = action_run.id if action_run else None
            token = getattr(action_run, "_plain_confirmation_token", None) if action_run else None
            tool_results.append(
                AiToolInvocationResult(
                    tool_name="automation_proposal",
                    status="SUCCESS",
                    summary="Draft action prepared. Confirm explicitly before execution.",
                    source_area="automation",
                    data={
                        "action_run_id": run_id,
                        "action_key": proposal.action_key,
                        "rule_code": proposal.rule_code,
                        "label": proposal.label,
                        "risk_level": proposal.risk_level,
                        "requires_confirmation": proposal.requires_confirmation,
                        "preview": proposal.preview_text,
                        "confirmation_token_hint": f"****{token[-4:]}" if token else _token_hint(action_run) if action_run else None,
                        "next_step": "Call confirm action endpoint with action_run_id + confirmation_token.",
                    },
                )
            )
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                action="ACTION_PROPOSED",
                request_id=request_id,
                trace_id=request_id,
                resource="ai.automation",
                details=f"Proposed action {proposal.action_key}",
                details_json={"action_run_id": run_id, "rule_code": proposal.rule_code, "rule_id": rule.id if rule else None},
            )

    if _is_anomaly_prompt(prompt) and not blocked:
        settings = get_settings()
        anomaly_payload = await call_with_timeout(
            settings.ai_timeout_heavy_seconds,
            generate_anomaly_insights(
                db,
                tenant_id=tenant.id,
                user=user,
                request_id=request_id,
                session_id=session.id,
            ),
            error_message="Anomaly generation timed out. Please retry.",
        )
        tool_results.append(
            AiToolInvocationResult(
                tool_name="anomaly_insights",
                status="SUCCESS",
                summary=str(anomaly_payload.get("summary") or "Anomaly analysis completed."),
                source_area="insights",
                data={
                    "items": anomaly_payload.get("events", []),
                    "logic_version": anomaly_payload.get("logic_version"),
                    "scheduler_ready": anomaly_payload.get("scheduler_ready"),
                    "persisted_event_ids": anomaly_payload.get("persisted_event_ids", []),
                    "gemini_narrative": anomaly_payload.get("gemini_narrative"),
                },
            )
        )
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=session.id,
            message_id=user_msg.id,
            action="ANOMALY_INSIGHTS_GENERATED",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.insights",
            details="Anomaly insight run completed",
            details_json={
                "events_count": len(anomaly_payload.get("events", [])),
                "logic_version": anomaly_payload.get("logic_version"),
            },
        )

    for tool in selected_tools:
        t_tool = tracer.now_ms()
        from app.modules.ai_tool.erp_tools.registry import resolve_tool_auth

        tool_module, tool_perm, tool_safety, _access = resolve_tool_auth(
            tool.name,
            feature_flags=tenant.feature_flags,
            fallback_module=tool.source_area,
            fallback_permission_key=tool.permission_key,
            fallback_safety_class=tool.safety_class,  # type: ignore[arg-type]
        )
        allowed, pol_reason = await evaluate_ai_safety_for_user(
            db,
            user=user,
            tenant=tenant,
            tool_name=tool.name,
            module=tool_module,
            safety_class=tool_safety,
            permission_key=tool_perm,
        )
        if not allowed:
            result = AiToolInvocationResult(
                tool_name=tool.name,
                status="BLOCKED",
                summary=f"Blocked: {pol_reason or 'policy'}",
                source_area=tool.source_area,
                data={},
                error=pol_reason or "Policy denied",
                reason_code="POLICY_DENIED",
                error_category="authorization",
            )
            tool_results.append(result)
            tracer.span_end(
                f"tool:{tool.name}",
                t_tool,
                status="error",
                metadata={"blocked": True, "reason": pol_reason},
            )
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                action="TOOL_BLOCKED",
                severity="WARN",
                request_id=request_id,
                trace_id=request_id,
                resource=tool.name,
                details="Tool blocked by AI policy / RBAC",
                decision="deny",
                reason_code="POLICY_DENIED",
                error_category="authorization",
            )
            continue

        if await should_block_circuit(tool.name):
            result = AiToolInvocationResult(
                tool_name=tool.name,
                status="BLOCKED",
                summary=f"Tool {tool.name} is temporarily unavailable after repeated failures.",
                source_area=tool.source_area,
                data={},
                error="Circuit breaker open",
                reason_code="CIRCUIT_OPEN",
                error_category="reliability",
            )
            tool_results.append(result)
            tracer.span_end(f"tool:{tool.name}", t_tool, status="error", metadata={"circuit": True})
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                action="TOOL_BLOCKED",
                severity="WARN",
                request_id=request_id,
                trace_id=request_id,
                resource=tool.name,
                details="Tool blocked by circuit breaker",
                decision="deny",
                reason_code="CIRCUIT_OPEN",
                error_category="reliability",
            )
            continue

        invocation = await repository.create_tool_invocation(
            db,
            tenant_id=tenant.id,
            session_id=session.id,
            message_id=user_msg.id,
            invocation_code=f"TOOL-{uuid4().hex[:12].upper()}",
            tool_name=tool.name,
            input_json={"prompt": prompt[:300]},
        )

        start = perf_counter()
        try:
            settings = get_settings()
            if tool.passes_user:
                handler_call = tool.handler(db, tenant.id, prompt, user=user)
            else:
                handler_call = tool.handler(db, tenant.id, prompt)
            raw = await call_with_timeout(
                settings.ai_timeout_chat_seconds,
                handler_call,
                error_message=f"Tool {tool.name} timed out. Please retry.",
            )
            elapsed_ms = int((perf_counter() - start) * 1000)
            result = AiToolInvocationResult(
                tool_name=tool.name,
                status="SUCCESS",
                summary=str(raw.get("summary") or "Completed"),
                source_area=tool.source_area,
                data=raw.get("data") or {},
            )
            tool_results.append(result)
            await record_circuit_success(tool.name)
            await repository.finish_tool_invocation(
                db,
                invocation=invocation,
                status="SUCCESS",
                latency_ms=elapsed_ms,
                output_json=raw,
            )
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                tool_invocation_id=invocation.id,
                action="TOOL_EXECUTED",
                request_id=request_id,
                trace_id=request_id,
                resource=tool.name,
                details=f"Tool completed in {elapsed_ms}ms",
                details_json={"result_keys": list((raw.get("data") or {}).keys())},
                decision="allow",
                reason_code="TOOL_EXECUTED",
            )
            tracer.span_end(
                f"tool:{tool.name}",
                t_tool,
                metadata={"latency_ms": elapsed_ms, "status": "SUCCESS"},
            )
        except Exception as exc:
            elapsed_ms = int((perf_counter() - start) * 1000)
            await record_circuit_failure(tool.name)
            await repository.finish_tool_invocation(
                db,
                invocation=invocation,
                status="FAILED",
                latency_ms=elapsed_ms,
                error_text=str(exc),
            )
            tool_results.append(
                AiToolInvocationResult(
                    tool_name=tool.name,
                    status="FAILED",
                    summary=f"{tool.name} failed.",
                    source_area=tool.source_area,
                    error=str(exc),
                    data={},
                    reason_code="TOOL_EXECUTION_FAILED",
                    error_category="runtime",
                )
            )
            await audit.log_ai_event(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                session_id=session.id,
                message_id=user_msg.id,
                tool_invocation_id=invocation.id,
                action="TOOL_FAILED",
                severity="ERROR",
                request_id=request_id,
                trace_id=request_id,
                resource=tool.name,
                details=str(exc),
                decision="error",
                reason_code="TOOL_EXECUTION_FAILED",
                error_category="runtime",
            )
            tracer.span_end(
                f"tool:{tool.name}",
                t_tool,
                status="error",
                metadata={"error": str(exc)[:200]},
            )

    t_llm = tracer.now_ms()
    # ai_agent_budget_charge_v1: a run refused by the monthly AI cap / kill switch must not reach the paid LLM
    # through the legacy fallback either (agent_budget_ok is always True while the flag is off).
    if fast_fallback or not agent_budget_ok:
        assistant_text = _assistant_text(tool_results, intent_result.intent, blocked)
    else:
        assistant_text = await _assistant_text_with_llm(
            prompt,
            tool_results,
            intent_result.intent,
            blocked,
            tenant=tenant,
            screen_ctx=screen_ctx,
            on_llm_delta=on_llm_delta,
        )
    tracer.span_end("llm_compose", t_llm, metadata={})
    elapsed_ms = int((perf_counter() - overall_start) * 1000)
    prov = build_response_envelope(
        answer=assistant_text,
        tool_results=tool_results,
        primary_route=route_decision.primary_route,
        secondary_routes=route_decision.secondary_routes,
        total_latency_ms=elapsed_ms,
        model_used=None,
    )
    assistant_msg = await repository.create_message(
        db,
        tenant_id=tenant.id,
        session_id=session.id,
        sender_user_id=None,
        role="assistant",
        content=assistant_text,
        content_json={
            "request_id": request_id,
            "intent": intent_result.intent,
            "confidence": intent_result.confidence,
            "tool_results": [x.model_dump() for x in tool_results],
            "blocked": blocked,
            "ambiguous_rejected": ambiguous_rejected,
            "primary_route": route_decision.primary_route,
            "suggest_premium": route_decision.suggest_premium,
            "provenance": prov,
            "trace_spans": tracer.to_json(),
            "citations": [c.model_dump() for c in citations],
            **({"fallback_reason": agent_fallback_reason} if agent_fallback_reason else {}),
            **merge_route_metadata(
                tool_results=tool_results,
                route_labels=[route_decision.primary_route, *route_decision.secondary_routes],
            ),
        },
    )
    await repository.touch_session_last_message(db, session=session)
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session.id,
        message_id=assistant_msg.id,
        action="RESPONSE_SENT",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.response",
        details=assistant_text[:500],
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session.id,
        message_id=assistant_msg.id,
        action="REQUEST_COMPLETED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.request",
        details=f"Completed in {elapsed_ms}ms",
        details_json={
            "duration_ms": elapsed_ms,
            "intent": intent_result.intent,
            "tool_results_count": len(tool_results),
            "blocked": blocked,
            "spans": tracer.to_json(),
            **build_policy_metadata(decision="allow" if not blocked else "deny"),
        },
    )

    return AiChatResponse(
        session=_session_to_schema(session),
        user_message=_message_to_schema(user_msg),
        assistant_message=_message_to_schema(assistant_msg),
        detected_intent=intent_result.intent,
        confidence=intent_result.confidence,
        request_id=request_id,
        tool_results=tool_results,
        blocked=blocked,
        escalation=None,
        citations=citations,
    )


async def approve_escalation(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    session_id: int,
    message_id: int,
    tool_required: str,
    approved: bool,
) -> AiChatResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    if not approved:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Escalation request was not approved.")

    session = await repository.get_session(db, tenant_id=tenant.id, session_id=session_id)
    if not session or session.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    escalation_msg_row = (
        await db.execute(
            select(AiMessage).where(
                AiMessage.id == message_id,
                AiMessage.tenant_id == tenant.id,
                AiMessage.session_id == session.id,
                AiMessage.role == "assistant",
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if escalation_msg_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Escalation message not found")

    meta = dict(escalation_msg_row.content_json) if isinstance(escalation_msg_row.content_json, dict) else {}
    if not meta.get("escalation_pending"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Message is not pending escalation")

    # The client-sent tool_required is ignored; only the server-stored value is trusted.
    effective_tool = str(meta.get("tool_required") or "").strip()
    if not effective_tool:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="tool_required is missing")
    effective_tool = normalize_paid_mcp_tool_name(effective_tool)

    meta["escalation_pending"] = False
    meta["escalation_approved_by_user_id"] = user.id
    meta["escalation_approved_at"] = datetime.utcnow().isoformat()
    escalation_msg_row.content_json = meta
    await db.flush()

    request_id = uuid4().hex
    # Critical: preserve full session context (not only the latest prompt).
    session_messages = await repository.list_messages(
        db,
        tenant_id=tenant.id,
        session_id=session.id,
        limit=500,
    )
    history_rows = [m for m in session_messages if m.message_index <= escalation_msg_row.message_index]
    if not history_rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Escalation context history not found")
    latest_user_msg = next((m for m in reversed(history_rows) if m.role == "user"), None)
    if latest_user_msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Original user message not found")
    conversation: list[dict[str, str]] = []
    for row in history_rows:
        role = str(row.role or "user")
        if role not in {"user", "assistant", "system"}:
            role = "assistant" if role == "tool" else "user"
        conversation.append({"role": role, "content": row.content or ""})

    paid_provider = get_paid_llm_provider()
    if isinstance(paid_provider, PaidLlmProvider):
        paid_text = await paid_provider.generate_with_mcp_loop(
            conversation=conversation,
            tenant_id=tenant.id,
            requested_tool=effective_tool,
            tenant_system_prefix=build_tenant_system_prompt_line(tenant),
            user=user,
        )
    else:
        paid_prompt = (
            "User approved paid processing.\n"
            f"Requested tool: {effective_tool}\n"
            f"Conversation context: {json.dumps(conversation, default=str)[:12000]}"
        )
        paid_text = await paid_provider.generate(paid_prompt)
    paid_stripped = (paid_text or "").strip()
    if paid_stripped and "not configured" not in paid_stripped.lower():
        assistant_text = paid_stripped
    elif paid_stripped:
        assistant_text = paid_stripped
    else:
        assistant_text = (
            "Paid processing finished but the model returned no text. "
            "If you saw a made-up tool name before (e.g. system_resource_audit), approve again — "
            "the server now only forces tools that exist in ERP."
        )
    tool_result = AiToolInvocationResult(
        tool_name=effective_tool,
        status="SUCCESS",
        summary=(assistant_text[:500] + "…") if len(assistant_text) > 500 else assistant_text,
        source_area="mcp",
        data={
            "requested_tool": effective_tool,
            "context_messages": len(conversation),
            "escalation_message_id": escalation_msg_row.id,
        },
    )

    assistant_msg = await repository.create_message(
        db,
        tenant_id=tenant.id,
        session_id=session.id,
        sender_user_id=None,
        role="assistant",
        content=assistant_text,
        content_json={
            "request_id": request_id,
            "intent": "action_request",
            "confidence": 1.0,
            "tool_results": [tool_result.model_dump()],
            "blocked": False,
            "escalation_approved": True,
            "tool_required": effective_tool,
        },
    )
    await repository.touch_session_last_message(db, session=session)
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session.id,
        message_id=assistant_msg.id,
        action="ESCALATION_APPROVED_EXECUTED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.escalation",
        details=f"Executed approved escalation using {effective_tool}",
        details_json={
            "tool_required": effective_tool,
            "tool_status": "SUCCESS",
            "context_messages": len(conversation),
        },
    )

    return AiChatResponse(
        session=_session_to_schema(session),
        user_message=_message_to_schema(latest_user_msg),
        assistant_message=_message_to_schema(assistant_msg),
        detected_intent="action_request",
        confidence=1.0,
        request_id=request_id,
        tool_results=[tool_result],
        blocked=False,
        escalation=None,
    )


async def generate_report_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    prompt: str,
    session_id: int | None = None,
) -> AiReportRunResponse:
    start = perf_counter()
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    prompt = _normalize_prompt(prompt)
    request_id = uuid4().hex
    await _ensure_session_access(
        db,
        tenant=tenant,
        user=user,
        session_id=session_id,
        request_id=request_id,
        action="REPORT_SESSION_ACCESS_BLOCKED",
    )
    settings = get_settings()
    report_template, report_payload, report_narrative, report_error = await call_with_timeout(
        settings.ai_timeout_heavy_seconds,
        execute_report_request(
            db,
            tenant_id=tenant.id,
            user=user,
            prompt=prompt,
        ),
        error_message="Report generation timed out. Please retry with a narrower scope.",
    )
    if report_error or not report_template or report_payload is None or report_narrative is None:
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=session_id,
            action="REPORT_BLOCKED",
            severity="WARN",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.report",
            details=report_error or "Unable to determine report template",
            decision="deny",
            reason_code="REPORT_POLICY_BLOCK",
            error_category="policy",
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=report_error or "Report request blocked")

    row = await repository.create_report_run(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session_id,
        request_id=request_id,
        report_code=report_template.report_code,
        report_name=report_template.report_name,
        source_modules=report_template.source_modules,
        parameters_json={"prompt": prompt},
    )
    await repository.complete_report_run(
        db,
        row=row,
        status="SUCCESS",
        narrative_summary=report_narrative,
        result_json=report_payload,
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session_id,
        action="REPORT_GENERATED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.report",
        details=f"Generated report {report_template.report_code}",
        details_json={"report_run_id": row.id, "report_code": report_template.report_code},
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session_id,
        action="REPORT_REQUEST_COMPLETED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.report",
        details=f"Completed in {int((perf_counter() - start) * 1000)}ms",
    )
    return _report_to_schema(row)


async def generate_forecast_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    prompt: str,
    horizon_days: int,
    from_date: date | None,
    to_date: date | None,
    session_id: int | None = None,
) -> AiForecastRunResponse:
    start = perf_counter()
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    prompt = _normalize_prompt(prompt)
    request_id = uuid4().hex
    await _ensure_session_access(
        db,
        tenant=tenant,
        user=user,
        session_id=session_id,
        request_id=request_id,
        action="FORECAST_SESSION_ACCESS_BLOCKED",
    )
    settings = get_settings()
    template, payload, narrative, error = await call_with_timeout(
        settings.ai_timeout_heavy_seconds,
        execute_forecast_request(
            db,
            tenant_id=tenant.id,
            user=user,
            prompt=prompt,
            horizon_days=horizon_days,
            from_date=from_date,
            to_date=to_date,
        ),
        error_message="Forecast generation timed out. Please retry with a smaller range.",
    )
    if error or not template or payload is None or narrative is None:
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=session_id,
            action="FORECAST_BLOCKED",
            severity="WARN",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.forecast",
            details=error or "Unable to determine forecast template",
            decision="deny",
            reason_code="FORECAST_POLICY_BLOCK",
            error_category="policy",
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=error or "Forecast request blocked")

    row = await repository.create_forecast_run(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session_id,
        request_id=request_id,
        forecast_code=template.forecast_code,
        forecast_name=template.forecast_name,
        source_modules=template.source_modules,
        assumptions_json=payload.get("assumptions", {}),
        parameters_json={
            "prompt": prompt,
            "horizon_days": horizon_days,
            "from_date": from_date.isoformat() if from_date else None,
            "to_date": to_date.isoformat() if to_date else None,
        },
    )
    await repository.complete_forecast_run(
        db,
        row=row,
        status="SUCCESS",
        confidence_score=payload.get("confidence_score"),
        narrative_explanation=narrative,
        result_json=payload,
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session_id,
        action="FORECAST_GENERATED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.forecast",
        details=f"Generated forecast {template.forecast_code}",
        details_json={"forecast_run_id": row.id, "forecast_code": template.forecast_code},
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session_id,
        action="FORECAST_REQUEST_COMPLETED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.forecast",
        details=f"Completed in {int((perf_counter() - start) * 1000)}ms",
    )
    return _forecast_to_schema(row)


async def query_knowledge_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    query: str,
    top_k: int,
) -> AiKnowledgeQueryResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    query = _normalize_prompt(query)
    return await query_knowledge(
        db,
        tenant_id=tenant.id,
        user=user,
        query=query,
        top_k=top_k,
        request_id=uuid4().hex,
        session_id=None,
        message_id=None,
    )


async def propose_action_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    prompt: str,
    session_id: int | None = None,
) -> AiActionRunResponse:
    start = perf_counter()
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    prompt = _normalize_prompt(prompt)
    request_id = uuid4().hex
    await _ensure_session_access(
        db,
        tenant=tenant,
        user=user,
        session_id=session_id,
        request_id=request_id,
        action="ACTION_SESSION_ACCESS_BLOCKED",
    )
    _, proposal, run = await propose_action(
        db,
        tenant_id=tenant.id,
        user=user,
        prompt=prompt,
        request_id=request_id,
        session_id=session_id,
        message_id=None,
    )
    if proposal.blocked_reason or not run:
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=session_id,
            action="ACTION_BLOCKED",
            severity="WARN",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.automation",
            details=proposal.blocked_reason or "Blocked by policy",
            decision="deny",
            reason_code="ACTION_POLICY_BLOCK",
            error_category="policy",
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=proposal.blocked_reason or "Action blocked")
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session_id,
        action="ACTION_PROPOSED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.automation",
        details=f"Proposed action {run.action_key}",
        details_json={"action_run_id": run.id, "duration_ms": int((perf_counter() - start) * 1000)},
    )
    return _action_to_schema(run)


async def confirm_action_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    action_run_id: int,
    confirmation_token: str,
) -> AiActionRunResponse:
    start = perf_counter()
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    request_id = uuid4().hex
    run, output, error = await confirm_and_execute_action(
        db,
        tenant_id=tenant.id,
        user=user,
        action_run_id=action_run_id,
        confirmation_token=confirmation_token,
    )
    if error or not run:
        await audit.log_ai_event(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            session_id=None,
            action="ACTION_CONFIRM_BLOCKED",
            severity="WARN",
            request_id=request_id,
            trace_id=request_id,
            resource="ai.automation",
            details=error or "Action confirmation blocked",
            details_json={"action_run_id": action_run_id},
            decision="deny",
            reason_code="ACTION_CONFIRM_DENIED",
            error_category="authorization",
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=error or "Action confirmation blocked")
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=run.session_id,
        action="ACTION_EXECUTED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.automation",
        details=f"Executed action {run.action_key}",
        details_json={
            "action_run_id": run.id,
            "output_keys": list((output or {}).keys()),
            "duration_ms": int((perf_counter() - start) * 1000),
        },
    )
    return _action_to_schema(run)


async def generate_anomaly_insights_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    session_id: int | None = None,
) -> AiAnomalyGenerateResponse:
    start = perf_counter()
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    request_id = uuid4().hex
    await _ensure_session_access(
        db,
        tenant=tenant,
        user=user,
        session_id=session_id,
        request_id=request_id,
        action="ANOMALY_SESSION_ACCESS_BLOCKED",
    )
    settings = get_settings()
    payload = await call_with_timeout(
        settings.ai_timeout_heavy_seconds,
        generate_anomaly_insights(
            db,
            tenant_id=tenant.id,
            user=user,
            request_id=request_id,
            session_id=session_id,
        ),
        error_message="Anomaly generation timed out. Please retry.",
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session_id,
        action="ANOMALY_INSIGHTS_GENERATED",
        request_id=request_id,
        trace_id=request_id,
        resource="ai.insights",
        details="Direct anomaly insight run completed",
        details_json={
            "events_count": len(payload.get("events", [])),
            "logic_version": payload.get("logic_version"),
            "duration_ms": int((perf_counter() - start) * 1000),
        },
    )
    return AiAnomalyGenerateResponse(
        summary=str(payload.get("summary") or ""),
        gemini_narrative=payload.get("gemini_narrative"),
        events=list(payload.get("events") or []),
        persisted_event_ids=list(payload.get("persisted_event_ids") or []),
        logic_version=str(payload.get("logic_version") or "phase7-rules-v1"),
        scheduler_ready=bool(payload.get("scheduler_ready", True)),
    )


def _system_task_to_schema(row: AiSystemTask) -> AiSystemTaskResponse:
    return AiSystemTaskResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        session_id=row.session_id,
        task_code=row.task_code,
        task_type=row.task_type,
        task_category=row.task_category,
        status=row.status,
        priority=row.priority,
        requires_approval=row.requires_approval,
        simulation=bool(getattr(row, "simulation", False)),
        result_json=row.result_json,
        error_text=row.error_text,
        created_at=row.created_at,
        completed_at=row.completed_at,
    )


async def create_system_task_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    body: AiSystemTaskCreateRequest,
) -> AiSystemTaskResponse:
    from app.modules.ai_tool.tasks.executor import execute_system_task_inline
    from app.modules.ai_tool.tasks.policies import classify_task

    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    from app.modules.ai_tool.tasks.policy_engine import evaluate_task_creation_policy

    ok_policy, pol_reason = await evaluate_task_creation_policy(
        db,
        tenant_id=tenant.id,
        task_type=body.task_type,
        simulation=body.simulation,
    )
    if not ok_policy:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=pol_reason or "Task creation blocked by policy.",
        )

    cat, requires = classify_task(body.task_type)
    code = f"TSK-{uuid4().hex[:10].upper()}"
    status_init = "pending_approval" if requires else "queued"
    row = await repository.create_system_task(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=body.session_id,
        task_code=code,
        task_type=body.task_type,
        task_category=cat,
        status=status_init,
        priority=body.priority,
        execution_conditions=body.execution_conditions,
        payload=body.payload,
        requires_approval=requires,
        idempotency_key=body.idempotency_key,
        simulation=body.simulation,
    )
    if not requires:
        row.queued_at = datetime.utcnow()
        await execute_system_task_inline(db, row)
    return _system_task_to_schema(row)


async def list_system_tasks_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    limit: int,
) -> list[AiSystemTaskResponse]:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    rows = await repository.list_system_tasks(db, tenant_id=tenant.id, limit=limit)
    return [_system_task_to_schema(r) for r in rows]


async def get_system_task_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    task_id: int,
) -> AiSystemTaskResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row = await repository.get_system_task(db, tenant_id=tenant.id, task_id=task_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return _system_task_to_schema(row)


async def approve_system_task_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    task_id: int,
) -> AiSystemTaskResponse:
    from app.modules.ai_tool.tasks.executor import execute_system_task_inline

    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row = await repository.get_system_task(db, tenant_id=tenant.id, task_id=task_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if not row.requires_approval or row.status != "pending_approval":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Task is not awaiting approval")
    row.approved_by_user_id = user.id
    row.approved_at = datetime.utcnow()
    row.status = "queued"
    row.queued_at = datetime.utcnow()
    await execute_system_task_inline(db, row)
    return _system_task_to_schema(row)


async def cancel_system_task_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    task_id: int,
) -> AiSystemTaskResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row = await repository.get_system_task(db, tenant_id=tenant.id, task_id=task_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if row.status in {"completed", "cancelled", "failed"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Task cannot be cancelled")
    row.status = "cancelled"
    await db.flush()
    return _system_task_to_schema(row)


def _feedback_row_to_schema(row: AiFeedback) -> AiFeedbackResponse:
    return AiFeedbackResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        message_id=row.message_id,
        trace_id=row.trace_id,
        rating=row.rating,
        feedback_category=row.feedback_category,
        flagged_for_review=row.flagged_for_review,
        created_at=row.created_at,
    )


def _artifact_row_to_schema(row: AiApprovalArtifact) -> AiApprovalArtifactResponse:
    return AiApprovalArtifactResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        artifact_code=row.artifact_code,
        artifact_type=row.artifact_type,
        source_tool=row.source_tool,
        source_module=row.source_module,
        status=row.status,
        original_input_json=row.original_input_json,
        generated_payload_json=row.generated_payload_json,
        diff_json=row.diff_json,
        committed_payload_json=row.committed_payload_json,
        commit_reference=row.commit_reference,
        reviewer_comments=row.reviewer_comments,
        created_at=row.created_at,
        expires_at=row.expires_at,
    )


async def submit_ai_feedback_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    body: AiFeedbackSubmitRequest,
) -> AiFeedbackResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    session_id: int | None = None
    if body.message_id is not None:
        msg = await repository.get_ai_message(db, tenant_id=tenant.id, message_id=body.message_id)
        if not msg:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
        session_id = msg.session_id
    row = await repository.create_ai_feedback(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session_id,
        message_id=body.message_id,
        trace_id=body.trace_id,
        rating=body.rating,
        correction_text=body.correction_text,
        feedback_category=body.feedback_category,
        flagged_for_review=body.flagged_for_review,
        detected_intent=body.detected_intent,
        route_used=body.route_used,
        tools_used=body.tools_used,
        retrieval_method=body.retrieval_method,
        model_used=body.model_used,
        confidence=body.confidence,
    )
    await audit.log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=session_id,
        message_id=body.message_id,
        action="AI_FEEDBACK_SUBMITTED",
        trace_id=body.trace_id,
        resource="ai.feedback",
        details_json={"rating": body.rating, "category": body.feedback_category},
    )
    return _feedback_row_to_schema(row)


async def list_approval_artifacts_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    status_filter: str | None,
    limit: int,
) -> list[AiApprovalArtifactResponse]:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    rows = await approval_artifact_service.list_artifacts_for_tenant(
        db, tenant_id=tenant.id, status=status_filter, limit=limit
    )
    return [_artifact_row_to_schema(r) for r in rows]


async def get_approval_artifact_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    artifact_id: int,
) -> AiApprovalArtifactResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row = await approval_artifact_service.get_artifact(db, tenant_id=tenant.id, artifact_id=artifact_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")
    return _artifact_row_to_schema(row)


async def approve_approval_artifact_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    artifact_id: int,
    body: AiApprovalArtifactReviewRequest,
) -> AiApprovalArtifactResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row = await approval_artifact_service.approve_artifact(
        db,
        tenant_id=tenant.id,
        artifact_id=artifact_id,
        reviewer=user,
        comments=body.comments,
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Artifact not found or cannot be approved in its current state.",
        )
    return _artifact_row_to_schema(row)


async def reject_approval_artifact_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    artifact_id: int,
    body: AiApprovalArtifactReviewRequest,
) -> AiApprovalArtifactResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row = await approval_artifact_service.reject_artifact(
        db,
        tenant_id=tenant.id,
        artifact_id=artifact_id,
        reviewer=user,
        comments=body.comments,
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Artifact not found or cannot be rejected in its current state.",
        )
    return _artifact_row_to_schema(row)


async def commit_approval_artifact_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    artifact_id: int,
) -> AiApprovalArtifactCommitResult:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row, erp_result, err = await approval_artifact_service.commit_artifact(
        db, tenant_id=tenant.id, artifact_id=artifact_id, user=user
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=err or "Artifact not found",
        )
    return AiApprovalArtifactCommitResult(
        artifact=_artifact_row_to_schema(row),
        erp_result=erp_result,
        error=err,
    )


async def rollback_approval_artifact_direct(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    artifact_id: int,
    body: AiApprovalArtifactRollbackRequest,
) -> AiApprovalArtifactResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row = await approval_artifact_service.rollback_artifact(
        db,
        tenant_id=tenant.id,
        artifact_id=artifact_id,
        user=user,
        reason=body.reason,
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Artifact not found or rollback is only allowed for committed artifacts.",
        )
    return _artifact_row_to_schema(row)
