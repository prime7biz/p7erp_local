from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_tool import AiSystemTask
from app.modules.ai_tool.tasks.dead_letter import record_dead_letter
from app.modules.ai_tool.tasks.lifecycle import can_transition

logger = logging.getLogger(__name__)

TaskHandler = Callable[[AsyncSession, AiSystemTask], Awaitable[dict[str, Any]]]


async def _handler_echo(_db: AsyncSession, task: AiSystemTask) -> dict[str, Any]:
    """Explicit allowlisted smoke-test handler (task_type ``echo`` / ``data_quality_ping`` only)."""
    return {
        "handled": True,
        "task_type": task.task_type,
        "message": "Echo/smoke handler OK.",
        "payload": task.payload or {},
    }


TASK_HANDLERS: dict[str, TaskHandler] = {}


def register_handler(task_type: str, fn: TaskHandler) -> None:
    TASK_HANDLERS[task_type.lower()] = fn


def resolve_handler(task_type: str) -> TaskHandler | None:
    """Return the registered handler, or None when the type is unknown (Wave 3: no silent echo fallback)."""
    return TASK_HANDLERS.get((task_type or "").lower())


# Explicit smoke-test types only — unknown types fail closed (see execute_system_task_inline).
register_handler("data_quality_ping", _handler_echo)
register_handler("echo", _handler_echo)


class UnknownSystemTaskTypeError(ValueError):
    """Raised when a system task has no registered handler."""


async def execute_system_task_inline(db: AsyncSession, row: AiSystemTask) -> None:
    """
    Run task synchronously inside the request/MCP transaction.
    Unknown task types fail closed (no echo fallback). On repeated failures, moves to dead-letter
    after max_retries.
    """
    handler = resolve_handler(row.task_type)
    if handler is None:
        err = f"Unknown system task type '{row.task_type}'. Register a handler or use an allowlisted type."
        logger.warning("system_task_unknown_type task_id=%s type=%s", row.id, row.task_type)
        row.status = "failed"
        row.error_text = err
        row.completed_at = datetime.utcnow()
        await record_dead_letter(
            db,
            tenant_id=row.tenant_id,
            original_task_id=row.id,
            failure_reason=err,
            last_payload=row.payload,
            retry_exhausted=True,
        )
        await db.flush()
        return

    if row.simulation:
        row.status = "running"
        row.started_at = datetime.utcnow()
        await db.flush()
        try:
            preview = await handler(db, row)
            row.result_json = {"simulated": True, "preview": preview}
            row.status = "completed"
            row.completed_at = datetime.utcnow()
            row.error_text = None
        except Exception as exc:  # noqa: BLE001
            row.status = "failed"
            row.error_text = str(exc)
            row.completed_at = datetime.utcnow()
        await db.flush()
        return

    if row.scheduled_at and row.scheduled_at > datetime.utcnow():
        return

    prev = row.status
    if not can_transition(prev, "running"):
        logger.warning("Skipping illegal transition %s -> running for task %s", prev, row.id)
        return

    row.status = "running"
    row.started_at = datetime.utcnow()
    await db.flush()

    try:
        result = await handler(db, row)
        row.result_json = result
        row.status = "completed"
        row.completed_at = datetime.utcnow()
        row.error_text = None
    except Exception as exc:  # noqa: BLE001
        logger.exception("System task %s failed", row.id)
        row.retry_count = int(row.retry_count or 0) + 1
        row.error_text = str(exc)
        if row.retry_count >= row.max_retries:
            row.status = "failed"
            row.completed_at = datetime.utcnow()
            await record_dead_letter(
                db,
                tenant_id=row.tenant_id,
                original_task_id=row.id,
                failure_reason=str(exc),
                last_payload=row.payload,
                retry_exhausted=True,
            )
        else:
            backoff_seconds = min(300, 2 ** int(row.retry_count or 0))
            row.status = "queued"
            row.queued_at = datetime.utcnow()
            row.scheduled_at = datetime.utcnow() + timedelta(seconds=backoff_seconds)
    await db.flush()
