"""Zero-token Instant Answer Box (Enterprise AI Phase 1).

Matches a short factual question to one Metric Registry entry, runs the deterministic
compute path, and returns a structured assistant response with ui_blocks — no LLM call.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant, User
from app.modules.ai_tool import audit, repository
from app.modules.ai_tool.agent.catalog import AgentContext, check_gate
from app.modules.ai_tool.guardrails import build_policy_metadata
from app.modules.ai_tool.provenance import build_response_envelope
from app.modules.ai_tool.schemas import AiChatResponse, AiCitation, AiToolInvocationResult
from app.modules.ai_tool.semantic.metric_registry import MetricDef, match_metric
from app.modules.ai_tool.tracing import RequestTracer

logger = logging.getLogger(__name__)


@dataclass
class InstantAnswer:
    text: str
    metric: MetricDef
    tool_result: AiToolInvocationResult
    ui_blocks: list[dict[str, Any]]
    citations: list[AiCitation]
    latency_ms: int


def build_ui_blocks(metric: MetricDef, payload: dict[str, Any]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    # R1-5: provenance classes shown in the UI: Actual, Calculated, Estimated, Forecast, Hypothetical,
    # Recommendation, Unavailable. A blocked / empty metric is always "Unavailable".
    provenance = "Unavailable" if payload.get("blocked") else metric.provenance
    kpis = payload.get("kpis") if isinstance(payload.get("kpis"), list) else []
    if kpis:
        blocks.append(
            {
                "type": "kpi_strip",
                "provenance": provenance,
                "items": [
                    {
                        "label": str(k.get("label") or ""),
                        "value": str(k.get("value") or ""),
                        "unit": str(k.get("unit") or metric.unit),
                    }
                    for k in kpis
                    if isinstance(k, dict)
                ][:6],
            }
        )
    rows = payload.get("rows") if isinstance(payload.get("rows"), list) else []
    if rows:
        # Flatten first row keys for columns.
        cols: list[str] = []
        for row in rows:
            if isinstance(row, dict):
                for key in row:
                    if key not in cols:
                        cols.append(str(key))
        blocks.append(
            {
                "type": "data_table",
                "provenance": provenance,
                "columns": cols[:6],
                "rows": [
                    {str(k): ("" if v is None else str(v)) for k, v in row.items()}
                    for row in rows
                    if isinstance(row, dict)
                ][:12],
            }
        )
    blocks.append(
        {
            "type": "sources",
            "items": [{"label": metric.label, "href": metric.href, "provenance": provenance}],
        }
    )
    return blocks


async def run_instant_metric(ctx: AgentContext, metric: MetricDef) -> InstantAnswer | None:
    allowed, reason = await check_gate(ctx, metric.tool_name, metric.gate)
    if not allowed:
        return InstantAnswer(
            text=f"That figure is not available for your role ({reason or 'no permission'}).",
            metric=metric,
            tool_result=AiToolInvocationResult(
                tool_name=metric.tool_name,
                status="BLOCKED",
                summary=reason or "Blocked by permissions.",
                source_area=metric.gate.module,
                reason_code="POLICY_DENIED",
                error_category="authorization",
            ),
            ui_blocks=[],
            citations=[],
            latency_ms=0,
        )
    start = perf_counter()
    try:
        payload = await metric.compute(ctx)
    except Exception:
        logger.exception("ai_instant_metric_failed metric=%s tenant_id=%s", metric.metric_id, ctx.tenant.id)
        return None
    latency_ms = int((perf_counter() - start) * 1000)
    if not isinstance(payload, dict):
        return None
    if payload.get("blocked"):
        return InstantAnswer(
            text=str(payload.get("summary") or "This metric is not available."),
            metric=metric,
            tool_result=AiToolInvocationResult(
                tool_name=metric.tool_name,
                status="BLOCKED",
                summary=str(payload.get("summary") or "Blocked."),
                source_area=metric.gate.module,
                data=payload.get("data") if isinstance(payload.get("data"), dict) else {},
                reason_code="FEATURE_OR_ROLE_BLOCKED",
            ),
            ui_blocks=[],
            citations=[AiCitation(label=metric.label, href=metric.href, record_type="metric")],
            latency_ms=latency_ms,
        )
    text = str(payload.get("summary") or f"{metric.label}: ready.")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    ui_blocks = build_ui_blocks(metric, payload)
    return InstantAnswer(
        text=text,
        metric=metric,
        tool_result=AiToolInvocationResult(
            tool_name=metric.tool_name,
            status="SUCCESS",
            summary=text[:1000],
            source_area=metric.gate.module,
            data={**data, "ui_blocks": ui_blocks, "metric_id": metric.metric_id},
        ),
        ui_blocks=ui_blocks,
        citations=[AiCitation(label=metric.label, href=metric.href, record_type="metric")],
        latency_ms=latency_ms,
    )


async def try_instant_answer(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    session,
    user_msg,
    prompt: str,
    request_id: str,
    intent_result: Any,
    screen_citations: list[AiCitation],
    tracer: RequestTracer,
    overall_start: float,
) -> AiChatResponse | None:
    """Return an AiChatResponse when the prompt matches one Metric Registry KPI; else None."""
    from app.common.tenant_feature_keys import is_ai_instant_answer_v1_enabled
    from app.modules.ai_tool.service import _message_to_schema, _session_to_schema

    if not is_ai_instant_answer_v1_enabled(tenant.feature_flags):
        return None
    metric = match_metric(prompt)
    if metric is None:
        return None

    t0 = tracer.now_ms()
    ctx = AgentContext(
        db=db,
        tenant=tenant,
        user=user,
        session_id=session.id,
        message_id=user_msg.id,
        request_id=request_id,
    )
    answer = await run_instant_metric(ctx, metric)
    tracer.span_end(
        "instant_answer",
        t0,
        status="ok" if answer is not None else "error",
        metadata={"metric_id": metric.metric_id, "matched": answer is not None},
    )
    if answer is None:
        return None

    elapsed_ms = int((perf_counter() - overall_start) * 1000)
    seen = {c.href for c in screen_citations}
    citations = list(screen_citations)
    for c in answer.citations:
        if c.href not in seen:
            seen.add(c.href)
            citations.append(c)

    prov = build_response_envelope(
        answer=answer.text,
        tool_results=[answer.tool_result],
        primary_route="instant_metric",
        secondary_routes=[],
        total_latency_ms=elapsed_ms,
        model_used=None,
    )
    content_json: dict[str, Any] = {
        "request_id": request_id,
        "mode": "instant_metric",
        "intent": intent_result.intent,
        "confidence": intent_result.confidence,
        "tool_results": [answer.tool_result.model_dump()],
        "ui_blocks": answer.ui_blocks,
        "blocked": answer.tool_result.status == "BLOCKED",
        "ambiguous_rejected": False,
        "primary_route": "instant_metric",
        "suggest_premium": False,
        "provenance": prov,
        "trace_spans": tracer.to_json(),
        "citations": [c.model_dump() for c in citations],
        "metric": {
            "metric_id": metric.metric_id,
            "label": metric.label,
            "provenance": metric.provenance,
            "latency_ms": answer.latency_ms,
        },
    }
    assistant_msg = await repository.create_message(
        db,
        tenant_id=tenant.id,
        session_id=session.id,
        sender_user_id=None,
        role="assistant",
        content=answer.text,
        content_json=content_json,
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
        resource="ai.instant_metric",
        details=answer.text[:500],
        tools_called=[answer.tool_result.tool_name],
        latency_ms=elapsed_ms,
        cost_estimate_usd=0.0,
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
        details=f"Instant metric {metric.metric_id} in {elapsed_ms}ms (0 tokens)",
        details_json={
            "duration_ms": elapsed_ms,
            "intent": intent_result.intent,
            "mode": "instant_metric",
            "metric_id": metric.metric_id,
            "tool_results_count": 1,
            "blocked": answer.tool_result.status == "BLOCKED",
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
        tool_results=[answer.tool_result],
        blocked=answer.tool_result.status == "BLOCKED",
        escalation=None,
        citations=citations,
    )
