from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel
from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import is_ai_chat_streaming_v1_enabled, is_ai_prediction_log_v1_enabled
from app.database import get_db
from app.models import AiWeeklyReport, Tenant, User
from app.modules.ai_tool import repository, service
from app.modules.ai_tool.weekly_report_service import (
    get_report_by_id,
    get_weekly_report_status,
    list_weekly_report_deltas,
    list_weekly_reports,
    upsert_weekly_report,
)
from app.modules.ai_tool.automation import ensure_default_rules
from app.modules.dashboard.ai_services import generate_data_quality_scan
from app.modules.ai_tool.authz import ensure_tenant_access, require_ai_access
from app.modules.ai_tool.guardrails import enforce_ai_daily_tenant_quota, rate_limit_dependency
from app.modules.ai_tool.prediction_log import accuracy_summary
from app.modules.ai_tool.unified_approvals import (
    UnifiedApprovalDecisionRequest,
    UnifiedApprovalDecisionResponse,
    UnifiedApprovalListResponse,
)
from app.modules.ai_tool.schemas import (
    AiChatRequest,
    AiChatResponse,
    AiActionRunResponse,
    AiAnomalyEventResponse,
    AiAnomalyGenerateResponse,
    AiOpsOverviewResponse,
    AiConfirmActionRequest,
    AiFinanceForecastRequest,
    AiFinanceForecastResponse,
    AiForecastRunResponse,
    AiForecastSummaryResponse,
    AiForecastTemplateInfo,
    AiGenerateAnomalyInsightsRequest,
    AiGenerateForecastRequest,
    AiKnowledgeDocumentResponse,
    AiKnowledgeQueryRequest,
    AiKnowledgeQueryResponse,
    AiKnowledgeUploadRequest,
    AiKnowledgeUploadResponse,
    AiProposeActionRequest,
    AiGenerateReportRequest,
    AiMessageResponse,
    AiQuickAction,
    AiQuickActionsResponse,
    AiReportRunResponse,
    ApproveEscalationRequest,
    AiSessionCreateRequest,
    AiSessionResponse,
    AiApprovalArtifactCommitResult,
    AiApprovalArtifactResponse,
    AiApprovalArtifactReviewRequest,
    AiApprovalArtifactRollbackRequest,
    AiFeedbackResponse,
    AiFeedbackSubmitRequest,
    AiSystemTaskCreateRequest,
    AiSystemTaskResponse,
    AiWeeklyReportDeltaEntry,
    AiWeeklyReportGenerateRequest,
    AiWeeklyReportGenerateResponse,
    AiWeeklyReportListResponse,
    AiWeeklyReportResponse,
    AiWeeklyReportStatusResponse,
)


class AiAutomationRuleOut(BaseModel):
    rule_code: str
    action_key: str
    label: str
    description: str | None = None
    is_enabled: bool
    requires_confirmation: bool
    permission_key: str | None = None


router = APIRouter(prefix="/ai-tool", tags=["ai-tool"])
chat_limit = Depends(rate_limit_dependency("chat"))
read_limit = Depends(rate_limit_dependency("read"))
heavy_limit = Depends(rate_limit_dependency("heavy"))


async def ai_tool_daily_quota(tenant: Tenant = Depends(require_tenant)) -> None:
    await enforce_ai_daily_tenant_quota(tenant_id=tenant.id)


daily_quota = Depends(ai_tool_daily_quota)


def _weekly_report_to_response(
    r: AiWeeklyReport, delta: dict | None
) -> AiWeeklyReportResponse:
    delta_m: dict[str, AiWeeklyReportDeltaEntry] | None = None
    if delta:
        built = {
            k: AiWeeklyReportDeltaEntry(**v)
            for k, v in delta.items()
            if isinstance(v, dict)
        }
        delta_m = built or None
    return AiWeeklyReportResponse(
        id=r.id,
        tenant_id=r.tenant_id,
        week_start=r.week_start,
        week_end=r.week_end,
        narrative=r.narrative,
        kpi_snapshot_json=r.kpi_snapshot_json,
        delta=delta_m,
        created_at=r.created_at,
    )


@router.get("/weekly-reports/status", response_model=AiWeeklyReportStatusResponse)
async def weekly_reports_status(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    s = await get_weekly_report_status(db, tenant.id)
    return AiWeeklyReportStatusResponse(
        gemini_configured=s["gemini_configured"],
        current_week_start=s["current_week_start"],
        current_week_end=s["current_week_end"],
        has_current_week_report=s["has_current_week_report"],
        last_report_created_at=s["last_report_created_at"],
        next_scheduled_utc=s["next_scheduled_utc"],
    )


@router.get("/quick-actions", response_model=AiQuickActionsResponse)
async def list_quick_actions(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    custom = await repository.list_saved_prompts(db, tenant_id=tenant.id)
    if custom:
        return AiQuickActionsResponse(
            items=[
                AiQuickAction(
                    key=row.key,
                    label=row.label,
                    prompt=row.prompt_text,
                    source_area="custom",
                )
                for row in custom
            ]
        )
    return service.default_quick_actions()


@router.post("/sessions", response_model=AiSessionResponse, status_code=201)
async def create_session(
    body: AiSessionCreateRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = chat_limit,
):
    return await service.create_session(db, tenant=tenant, user=user, title=body.title)


@router.get("/sessions", response_model=list[AiSessionResponse])
async def list_sessions(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.list_user_sessions(db, tenant=tenant, user=user, limit=limit, offset=offset)


@router.get("/sessions/{session_id}/messages", response_model=list[AiMessageResponse])
async def list_messages(
    session_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.list_session_messages(db, tenant=tenant, user=user, session_id=session_id)


@router.post("/sessions/{session_id}/messages", response_model=AiChatResponse)
async def send_message(
    session_id: int,
    body: AiChatRequest,
    response: Response,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = chat_limit,
    __: None = daily_quota,
):
    result = await service.process_prompt(
        db,
        tenant=tenant,
        user=user,
        session_id=session_id,
        prompt=body.prompt.strip(),
        screen_context=body.context,
    )
    if result.escalation is not None:
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.post("/sessions/{session_id}/messages/stream")
async def send_message_stream(
    session_id: int,
    body: AiChatRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    _db: AsyncSession = Depends(get_db),
    _: None = chat_limit,
    __: None = daily_quota,
):
    """P2-11 / I5: stream chat answer as SSE (flag ai_chat_streaming_v1).

    Legacy OpenRouter rewrite emits live ``token`` deltas via ``on_llm_delta``.
    Agent / stub / cache-miss-free paths still finish then chunk. Use fetch (not
    EventSource) so Authorization headers work. Flag off → 404.
    """
    if not is_ai_chat_streaming_v1_enabled(tenant.feature_flags):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    # Plain ints, read while the request session is still open. The stream runs longer than
    # that session: middleware can close it while the model is working, and touching
    # ``tenant.id`` afterwards raises DetachedInstanceError and drops the reply.
    tenant_id = int(tenant.id)
    user_id = int(user.id)

    async def event_gen():
        import asyncio
        import logging

        yield service.format_sse("meta", {"status": "started"})
        queue: asyncio.Queue = asyncio.Queue()
        streamed_live = False
        log = logging.getLogger(__name__)

        async def on_llm_delta(text: str) -> None:
            nonlocal streamed_live
            streamed_live = True
            await queue.put(("token", text))

        async def on_tool_progress(tool_name: str, summary: str) -> None:
            await queue.put(("tool_progress", {"tool_name": tool_name, "summary": summary}))

        async def run_prompt() -> None:
            # Own session for the whole answer. The request session is closed when the
            # HTTP handler returns, which used to detach Tenant/User mid-reply so the
            # client got a 200 stream with no assistant message.
            from app.common.rls import bind_session_tenant
            from app.database import AsyncSessionLocal, safe_async_session_rollback

            try:
                async with AsyncSessionLocal() as stream_db:
                    try:
                        await bind_session_tenant(stream_db, tenant_id)
                        stream_tenant = await stream_db.get(Tenant, tenant_id)
                        stream_user = await stream_db.get(User, user_id)
                        if (
                            stream_tenant is None
                            or stream_user is None
                            or stream_user.tenant_id != tenant_id
                        ):
                            await queue.put(
                                ("http_error", HTTPException(status_code=404, detail="Not found"))
                            )
                            return
                        result = await service.process_prompt(
                            stream_db,
                            tenant=stream_tenant,
                            user=stream_user,
                            session_id=session_id,
                            prompt=body.prompt.strip(),
                            screen_context=body.context,
                            on_llm_delta=on_llm_delta,
                            on_tool_progress=on_tool_progress,
                        )
                        # process_prompt flushes the assistant row and commits only the user
                        # turn. Commit here so the reply survives after this session closes.
                        await stream_db.commit()
                        await queue.put(("done", result))
                    except HTTPException as exc:
                        await safe_async_session_rollback(stream_db)
                        await queue.put(("http_error", exc))
                    except Exception:  # noqa: BLE001 - stream must close cleanly
                        await safe_async_session_rollback(stream_db)
                        log.exception(
                            "ai_chat_stream_failed tenant_id=%s session_id=%s",
                            tenant_id,
                            session_id,
                        )
                        await queue.put(("error", None))
            except Exception:  # noqa: BLE001 - opening the session must not kill the stream
                log.exception(
                    "ai_chat_stream_failed tenant_id=%s session_id=%s",
                    tenant_id,
                    session_id,
                )
                await queue.put(("error", None))

        task = asyncio.create_task(run_prompt())
        try:
            while True:
                kind, payload = await queue.get()
                if kind == "token":
                    yield service.format_sse("token", {"text": payload})
                    continue
                if kind == "tool_progress":
                    yield service.format_sse("tool_progress", payload)
                    continue
                if kind == "http_error":
                    detail = payload.detail if isinstance(payload.detail, str) else "Request failed"
                    yield service.format_sse(
                        "error", {"detail": detail, "status_code": payload.status_code}
                    )
                    return
                if kind == "error":
                    yield service.format_sse(
                        "error", {"detail": "The assistant failed. Please try again."}
                    )
                    return
                # done
                result = payload
                if not streamed_live:
                    text = (result.assistant_message.content if result.assistant_message else "") or ""
                    for chunk in service.chunk_text_for_sse(text):
                        yield service.format_sse("token", {"text": chunk})
                yield service.format_sse("done", result.model_dump(mode="json"))
                return
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass
            else:
                await task

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/sessions/{session_id}/approve-escalation", response_model=AiChatResponse)
async def approve_escalation(
    session_id: int,
    body: ApproveEscalationRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
    __: None = daily_quota,
):
    return await service.approve_escalation(
        db,
        tenant=tenant,
        user=user,
        session_id=session_id,
        message_id=body.message_id,
        tool_required=body.tool_required.strip(),
        approved=body.approved,
    )


@router.get("/report-runs", response_model=list[AiReportRunResponse])
async def list_report_runs(
    limit: int = Query(default=30, ge=1, le=100),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.list_report_runs(db, tenant=tenant, user=user, limit=limit)


@router.post("/report-runs/generate", response_model=AiReportRunResponse, status_code=201)
async def generate_report(
    body: AiGenerateReportRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.generate_report_direct(
        db,
        tenant=tenant,
        user=user,
        prompt=body.prompt.strip(),
        session_id=body.session_id,
    )


@router.get("/forecast-runs", response_model=list[AiForecastRunResponse])
async def list_forecast_runs(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1000),
    forecast_code: str | None = Query(default=None),
    status: list[str] | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.list_forecast_runs(
        db,
        tenant=tenant,
        user=user,
        limit=limit,
        offset=offset,
        forecast_code=forecast_code,
        statuses=status,
        since=since,
        until=until,
        min_confidence=min_confidence,
    )


@router.get("/forecast-runs/summary", response_model=AiForecastSummaryResponse)
async def get_forecast_runs_summary(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.get_forecast_summary(db, tenant=tenant, user=user)


@router.get("/forecast-templates", response_model=list[AiForecastTemplateInfo])
async def list_forecast_templates(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.list_forecast_template_catalog(db, tenant=tenant, user=user)


@router.get("/forecast-runs/{run_id}", response_model=AiForecastRunResponse)
async def get_forecast_run(
    run_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.get_forecast_run_by_id(db, tenant=tenant, user=user, run_id=run_id)


@router.post("/forecast-runs/generate", response_model=AiForecastRunResponse, status_code=201)
async def generate_forecast(
    body: AiGenerateForecastRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.generate_forecast_direct(
        db,
        tenant=tenant,
        user=user,
        prompt=body.prompt.strip(),
        horizon_days=body.horizon_days,
        from_date=body.from_date,
        to_date=body.to_date,
        session_id=body.session_id,
    )


@router.delete("/forecast-runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_forecast_run(
    run_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    await service.delete_forecast_run(db, tenant=tenant, user=user, run_id=run_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/tasks", response_model=AiSystemTaskResponse, status_code=201)
async def create_ai_system_task(
    body: AiSystemTaskCreateRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.create_system_task_direct(db, tenant=tenant, user=user, body=body)


@router.get("/tasks", response_model=list[AiSystemTaskResponse])
async def list_ai_system_tasks(
    limit: int = Query(default=50, ge=1, le=200),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.list_system_tasks_direct(db, tenant=tenant, user=user, limit=limit)


@router.get("/tasks/{task_id}", response_model=AiSystemTaskResponse)
async def get_ai_system_task(
    task_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.get_system_task_direct(db, tenant=tenant, user=user, task_id=task_id)


@router.post("/tasks/{task_id}/approve", response_model=AiSystemTaskResponse)
async def approve_ai_system_task(
    task_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.approve_system_task_direct(db, tenant=tenant, user=user, task_id=task_id)


@router.post("/tasks/{task_id}/cancel", response_model=AiSystemTaskResponse)
async def cancel_ai_system_task(
    task_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.cancel_system_task_direct(db, tenant=tenant, user=user, task_id=task_id)


@router.get("/knowledge/documents", response_model=list[AiKnowledgeDocumentResponse])
async def list_knowledge_documents(
    limit: int = Query(default=100, ge=1, le=500),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.list_knowledge_documents(db, tenant=tenant, user=user, limit=limit)


@router.post("/knowledge/documents", response_model=AiKnowledgeUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_knowledge_document(
    body: AiKnowledgeUploadRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = chat_limit,
):
    """P2-13: upload a tenant SOP/manual as plain text (flag ai_tenant_knowledge_upload_v1)."""
    return await service.upload_tenant_knowledge_document(
        db,
        tenant=tenant,
        user=user,
        title=body.title.strip(),
        body=body.body,
        document_code=body.document_code,
        doc_type=body.doc_type,
        source_area=body.source_area,
        version_tag=body.version_tag,
    )


@router.post(
    "/knowledge/documents/upload-file",
    response_model=AiKnowledgeUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_knowledge_document_file(
    *,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    doc_type: str = Form(default="sop"),
    source_area: str = Form(default="knowledge"),
    version_tag: str | None = Form(default=None),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = chat_limit,
):
    """P2-13: multipart .txt/.md/.pdf upload (same flag; virus-scanned when ClamAV host is set)."""
    # Cap read before scan (SEC-L4-02): reject oversized uploads without loading unbounded bytes.
    from app.modules.ai_tool.knowledge import _MAX_TEXT_UPLOAD_BYTES

    raw = await file.read(_MAX_TEXT_UPLOAD_BYTES + 1)
    if len(raw) > _MAX_TEXT_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large (max {_MAX_TEXT_UPLOAD_BYTES // 1024} KB).",
        )
    return await service.upload_tenant_knowledge_file(
        db,
        tenant=tenant,
        user=user,
        filename=file.filename,
        content_type=file.content_type,
        raw=raw,
        title=title,
        doc_type=doc_type,
        source_area=source_area,
        version_tag=version_tag,
    )


@router.delete("/knowledge/documents/{document_id}", response_model=AiKnowledgeDocumentResponse)
async def deactivate_knowledge_document(
    document_id: int = Path(..., ge=1),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = chat_limit,
):
    """P2-13: soft-deactivate a tenant-owned knowledge document (same flag)."""
    return await service.deactivate_tenant_knowledge_document(
        db, tenant=tenant, user=user, document_id=document_id
    )


@router.post("/knowledge/query", response_model=AiKnowledgeQueryResponse)
async def query_knowledge(
    body: AiKnowledgeQueryRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = chat_limit,
):
    return await service.query_knowledge_direct(
        db,
        tenant=tenant,
        user=user,
        query=body.query.strip(),
        top_k=body.top_k,
    )


@router.get("/actions/runs", response_model=list[AiActionRunResponse])
async def list_action_runs(
    limit: int = Query(default=30, ge=1, le=200),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.list_action_runs(db, tenant=tenant, user=user, limit=limit)


@router.post("/actions/propose", response_model=AiActionRunResponse, status_code=201)
async def propose_action(
    body: AiProposeActionRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.propose_action_direct(
        db,
        tenant=tenant,
        user=user,
        prompt=body.prompt.strip(),
        session_id=body.session_id,
    )


@router.post("/actions/{action_run_id}/confirm", response_model=AiActionRunResponse)
async def confirm_action(
    action_run_id: int,
    body: AiConfirmActionRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.confirm_action_direct(
        db,
        tenant=tenant,
        user=user,
        action_run_id=action_run_id,
        confirmation_token=body.confirmation_token.strip(),
    )


@router.get("/anomalies/events", response_model=list[AiAnomalyEventResponse])
async def list_anomaly_events(
    limit: int = Query(default=50, ge=1, le=300),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.list_anomaly_events(db, tenant=tenant, user=user, limit=limit)


@router.post("/anomalies/generate", response_model=AiAnomalyGenerateResponse)
async def generate_anomaly_insights(
    body: AiGenerateAnomalyInsightsRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.generate_anomaly_insights_direct(
        db,
        tenant=tenant,
        user=user,
        session_id=body.session_id,
    )


@router.get("/weekly-reports", response_model=AiWeeklyReportListResponse)
async def weekly_reports_list(
    limit: int = Query(default=24, ge=1, le=100),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    rows = await list_weekly_reports(db, tenant.id, limit=limit)
    delta_list = await list_weekly_report_deltas(db, tenant.id, rows)
    return AiWeeklyReportListResponse(
        items=[_weekly_report_to_response(r, d) for r, d in zip(rows, delta_list, strict=True)]
    )


@router.get("/weekly-reports/{report_id}", response_model=AiWeeklyReportResponse)
async def weekly_report_get(
    report_id: int = Path(..., ge=1),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row = await get_report_by_id(db, tenant.id, report_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    deltas = await list_weekly_report_deltas(db, tenant.id, [row])
    return _weekly_report_to_response(row, deltas[0] if deltas else None)


@router.post("/weekly-reports/generate", response_model=AiWeeklyReportGenerateResponse)
async def weekly_report_generate(
    body: AiWeeklyReportGenerateRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
    __: None = daily_quota,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    row, gen_status = await upsert_weekly_report(
        db, tenant.id, force=body.force, target_date=body.target_date
    )
    if not row:
        return AiWeeklyReportGenerateResponse(status=gen_status, report=None)
    d_list = await list_weekly_report_deltas(db, tenant.id, [row])
    return AiWeeklyReportGenerateResponse(
        status=gen_status,
        report=_weekly_report_to_response(row, d_list[0] if d_list else None),
    )


@router.post("/data-quality-scan")
async def data_quality_scan(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    """Scan for common data issues + optional Gemini narrative."""
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    return await generate_data_quality_scan(db, tenant.id)


@router.get("/accuracy")
async def prediction_accuracy(
    capability: str | None = Query(default=None, max_length=64),
    since: date | None = Query(default=None),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    """P1-1: prediction-outcome accuracy counts (tenant-scoped). Empty summary when flag off."""
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    if not is_ai_prediction_log_v1_enabled(tenant.feature_flags):
        return {
            "capability": capability,
            "since": since.isoformat() if since else None,
            "prediction_count": 0,
            "outcome_count": 0,
            "pct_with_outcomes": None,
            "enough_outcomes": False,
            "mae_days": None,
            "mean_error_days": None,
            "error_sample_count": 0,
            "on_time_pct": None,
            "on_time_sample_count": 0,
            "enabled": False,
            "metric_note": "Prediction log is off (ai_prediction_log_v1).",
        }
    summary = await accuracy_summary(db, tenant_id=tenant.id, capability=capability, since=since)
    summary["enabled"] = True
    return summary


@router.get("/automation/rules", response_model=list[AiAutomationRuleOut])
async def list_automation_rules(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    """List tenant AI automation rules (ensures default templates exist)."""
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    await ensure_default_rules(db, tenant_id=tenant.id)
    rows = await repository.list_automation_rules(db, tenant_id=tenant.id)
    await db.commit()
    return [
        AiAutomationRuleOut(
            rule_code=r.rule_code,
            action_key=r.action_key,
            label=r.label,
            description=r.description,
            is_enabled=r.is_enabled,
            requires_confirmation=r.requires_confirmation,
            permission_key=r.permission_key,
        )
        for r in rows
    ]


@router.get("/ops/overview", response_model=AiOpsOverviewResponse)
async def ops_overview(
    period_hours: int = Query(default=24, ge=1, le=168),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.get_ops_overview(db, tenant=tenant, user=user, period_hours=period_hours)


@router.post("/feedback", response_model=AiFeedbackResponse, status_code=201)
async def submit_ai_feedback(
    body: AiFeedbackSubmitRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = chat_limit,
):
    return await service.submit_ai_feedback_direct(db, tenant=tenant, user=user, body=body)


@router.get("/artifacts", response_model=list[AiApprovalArtifactResponse])
async def list_ai_artifacts(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.list_approval_artifacts_direct(
        db, tenant=tenant, user=user, status_filter=status_filter, limit=limit
    )


@router.get("/artifacts/{artifact_id}", response_model=AiApprovalArtifactResponse)
async def get_ai_artifact(
    artifact_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    return await service.get_approval_artifact_direct(
        db, tenant=tenant, user=user, artifact_id=artifact_id
    )


@router.post("/artifacts/{artifact_id}/approve", response_model=AiApprovalArtifactResponse)
async def approve_ai_artifact(
    artifact_id: int,
    body: AiApprovalArtifactReviewRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.approve_approval_artifact_direct(
        db, tenant=tenant, user=user, artifact_id=artifact_id, body=body
    )


@router.post("/artifacts/{artifact_id}/reject", response_model=AiApprovalArtifactResponse)
async def reject_ai_artifact(
    artifact_id: int,
    body: AiApprovalArtifactReviewRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.reject_approval_artifact_direct(
        db, tenant=tenant, user=user, artifact_id=artifact_id, body=body
    )


@router.post("/artifacts/{artifact_id}/commit", response_model=AiApprovalArtifactCommitResult)
async def commit_ai_artifact(
    artifact_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.commit_approval_artifact_direct(
        db, tenant=tenant, user=user, artifact_id=artifact_id
    )


@router.post("/artifacts/{artifact_id}/rollback", response_model=AiApprovalArtifactResponse)
async def rollback_ai_artifact(
    artifact_id: int,
    body: AiApprovalArtifactRollbackRequest,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    return await service.rollback_approval_artifact_direct(
        db, tenant=tenant, user=user, artifact_id=artifact_id, body=body
    )


@router.get("/approvals-briefing")
async def approvals_briefing(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    """Deterministic ranked pending-approvals briefing for All Approvals (Wave 1A). Counts only."""
    ensure_tenant_access(user, tenant)
    from app.modules.ai_tool.screen_context import can_access_module
    from app.modules.ai_tool.tools.approvals_tools import build_approvals_briefing

    return await build_approvals_briefing(
        db,
        tenant_id=tenant.id,
        include_finance=await can_access_module(db, tenant, user, "finance.access"),
        include_hr=await can_access_module(db, tenant, user, "hr.access"),
        include_inventory=await can_access_module(db, tenant, user, "inventory.access"),
    )


@router.get("/approvals", response_model=UnifiedApprovalListResponse)
async def list_unified_ai_approvals(
    status_filter: str = Query(default="pending", alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = read_limit,
):
    """Aggregated pending AI approvals (flag ``ai_unified_approvals_enabled``)."""
    from app.modules.ai_tool.unified_approvals import list_unified_approvals

    filt = "pending" if status_filter not in ("pending", "all") else status_filter  # type: ignore[assignment]
    return await list_unified_approvals(
        db, tenant=tenant, user=user, status_filter=filt, limit=limit  # type: ignore[arg-type]
    )


@router.post("/approvals/{source}/{record_id}/approve", response_model=UnifiedApprovalDecisionResponse)
async def approve_unified_ai_approval(
    source: str = Path(..., pattern="^(artifact|governance|action_run|governed_ai)$"),
    record_id: int = Path(..., ge=1),
    body: UnifiedApprovalDecisionRequest | None = None,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    from app.modules.ai_tool.unified_approvals import decide_unified_approval

    return await decide_unified_approval(
        db,
        tenant=tenant,
        user=user,
        source=source,  # type: ignore[arg-type]
        record_id=record_id,
        decision="approve",
        comments=(body.comments if body else None),
        exception_key=(body.exception_key if body else None),
        confirmation_token=(body.confirmation_token if body else None),
    )


@router.post("/approvals/{source}/{record_id}/reject", response_model=UnifiedApprovalDecisionResponse)
async def reject_unified_ai_approval(
    source: str = Path(..., pattern="^(artifact|governance|action_run|governed_ai)$"),
    record_id: int = Path(..., ge=1),
    body: UnifiedApprovalDecisionRequest | None = None,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    from app.modules.ai_tool.unified_approvals import decide_unified_approval

    return await decide_unified_approval(
        db,
        tenant=tenant,
        user=user,
        source=source,  # type: ignore[arg-type]
        record_id=record_id,
        decision="reject",
        comments=(body.comments if body else None),
        exception_key=(body.exception_key if body else None),
        confirmation_token=(body.confirmation_token if body else None),
    )


@router.post("/finance/forecast", response_model=AiFinanceForecastResponse)
async def finance_forecast(
    body: AiFinanceForecastRequest | None = None,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
    __: None = Depends(ai_tool_daily_quota),
):
    """Cash-flow projection heuristic + optional LLM narrative (Phase 4 MVP)."""
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    from app.common.permissions import PERMISSION_AI_FINANCE_FORECAST, assert_hr_manager_or_permission
    from app.modules.ai_tool.finance_forecast_service import build_finance_forecast

    await assert_hr_manager_or_permission(
        db, user, tenant.id, permission_key=PERMISSION_AI_FINANCE_FORECAST
    )
    req = body or AiFinanceForecastRequest()
    result = await build_finance_forecast(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        horizon_days=req.horizon_days,
        from_date=req.from_date.isoformat() if req.from_date else None,
        to_date=req.to_date.isoformat() if req.to_date else None,
    )
    return AiFinanceForecastResponse(**result)


class _PredictLookbackBody(BaseModel):
    lookback_days: int | None = None
    style_id: int | None = None
    line_id: int | None = None
    machine_id: str | None = None


@router.post("/predictions/defect-risk")
async def ai_predictions_defect_risk(
    body: _PredictLookbackBody | None = None,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    from app.common.permissions import PERMISSION_AI_DEFECT_PREDICT, assert_soft_permission_allowed
    from app.modules.production.predictive_heuristic_service import build_defect_risk_suggestions

    await assert_soft_permission_allowed(db, user, tenant.id, permission_key=PERMISSION_AI_DEFECT_PREDICT)
    days = (body.lookback_days if body else None) or 14
    return await build_defect_risk_suggestions(db, tenant_id=tenant.id, lookback_days=days)


@router.post("/predictions/maintenance")
async def ai_predictions_maintenance(
    body: _PredictLookbackBody | None = None,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    from app.common.permissions import PERMISSION_AI_MAINTENANCE_PREDICT, assert_soft_permission_allowed
    from app.modules.production.predictive_heuristic_service import build_maintenance_risk_suggestions

    await assert_soft_permission_allowed(
        db, user, tenant.id, permission_key=PERMISSION_AI_MAINTENANCE_PREDICT
    )
    days = (body.lookback_days if body else None) or 30
    return await build_maintenance_risk_suggestions(db, tenant_id=tenant.id, lookback_days=days)


@router.post("/predictions/line-balance")
async def ai_predictions_line_balance(
    body: _PredictLookbackBody | None = None,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    from app.common.permissions import PERMISSION_AI_LINE_BALANCE, assert_soft_permission_allowed
    from app.modules.production.predictive_heuristic_service import build_line_balance_suggestions

    await assert_soft_permission_allowed(db, user, tenant.id, permission_key=PERMISSION_AI_LINE_BALANCE)
    days = (body.lookback_days if body else None) or 7
    return await build_line_balance_suggestions(db, tenant_id=tenant.id, lookback_days=days)


@router.get("/hr/attendance-analysis")
async def hr_attendance_analysis(
    employee_id: int | None = None,
    period_months: int = 6,
    department_id: int | None = None,
    days: int | None = None,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    from app.common.permissions import PERMISSION_HR_AI_INSIGHTS_VIEW, assert_hr_manager_or_permission
    from app.common.tenant_feature_keys import is_ai_attendance_analysis_enabled
    from app.modules.ai_tool.ai_attendance_analysis_service import analyze_attendance_patterns

    if not is_ai_attendance_analysis_enabled(tenant.feature_flags):
        raise HTTPException(status_code=403, detail="Attendance analysis is disabled")
    await assert_hr_manager_or_permission(db, user, tenant.id, permission_key=PERMISSION_HR_AI_INSIGHTS_VIEW)
    return await analyze_attendance_patterns(
        db,
        tenant.id,
        employee_id=employee_id,
        period_months=period_months,
        department_id=department_id,
        days=days,
    )


@router.get("/hr/turnover-risk")
async def hr_turnover_risk(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    from app.common.permissions import PERMISSION_HR_AI_INSIGHTS_VIEW, assert_hr_manager_or_permission
    from app.common.tenant_feature_keys import is_ai_turnover_prediction_enabled
    from app.modules.ai_tool.ai_turnover_prediction_service import predict_turnover_risk

    if not is_ai_turnover_prediction_enabled(tenant.feature_flags):
        raise HTTPException(status_code=403, detail="Turnover prediction is disabled")
    await assert_hr_manager_or_permission(db, user, tenant.id, permission_key=PERMISSION_HR_AI_INSIGHTS_VIEW)
    return await predict_turnover_risk(db, tenant.id)


@router.get("/hr/payroll-anomalies")
async def hr_payroll_anomalies(
    run_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    from app.common.permissions import PERMISSION_HR_PAYROLL_MANAGE, assert_hr_manager_or_permission
    from app.common.tenant_feature_keys import is_ai_payroll_anomaly_detection_enabled
    from app.modules.ai_tool.ai_payroll_anomaly_service import detect_payroll_anomalies

    if not is_ai_payroll_anomaly_detection_enabled(tenant.feature_flags):
        raise HTTPException(status_code=403, detail="Payroll anomaly detection is disabled")
    await assert_hr_manager_or_permission(db, user, tenant.id, permission_key=PERMISSION_HR_PAYROLL_MANAGE)
    return await detect_payroll_anomalies(db, tenant.id, run_id)


@router.get("/hr/compliance-risk")
async def hr_compliance_risk(
    framework_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = heavy_limit,
):
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    from app.common.permissions import PERMISSION_HR_AI_INSIGHTS_VIEW, assert_hr_manager_or_permission
    from app.common.tenant_feature_keys import is_ai_compliance_risk_prediction_enabled
    from app.modules.ai_tool.ai_compliance_risk_service import predict_compliance_risks

    if not is_ai_compliance_risk_prediction_enabled(tenant.feature_flags):
        raise HTTPException(status_code=403, detail="Compliance risk prediction is disabled")
    await assert_hr_manager_or_permission(db, user, tenant.id, permission_key=PERMISSION_HR_AI_INSIGHTS_VIEW)
    return await predict_compliance_risks(db, tenant.id, framework_id)
