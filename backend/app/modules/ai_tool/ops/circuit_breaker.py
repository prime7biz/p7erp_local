"""Enterprise AI Phase 6: per-tenant circuit breaker for model calls (Redis).

Keys: ``p7:ai:cb:{tenant_id}`` = "open" marker with TTL; ``p7:ai:cb:{tenant_id}:fails`` = failure counter.
Settings (``app.config``): ``ai_circuit_breaker_enabled`` (default False), ``ai_circuit_breaker_failures``,
``ai_circuit_breaker_open_seconds``.

Behaviour: after N failures within the open window the breaker opens and ``breaker_is_open`` returns True, so the
caller fails closed with a clear message instead of hammering a failing provider. A success resets the counter.
If Redis is unavailable the breaker cannot track anything and stays closed (it never blocks because of its own
infrastructure being down).
"""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

BREAKER_OPEN_MESSAGE = "AI is temporarily paused after repeated errors. Please try again in a few minutes."


class AiCircuitOpenError(RuntimeError):
    pass


def breaker_key(tenant_id: int) -> str:
    return f"p7:ai:cb:{int(tenant_id)}"


def _fails_key(tenant_id: int) -> str:
    return breaker_key(tenant_id) + ":fails"


def breaker_enabled() -> bool:
    return bool(getattr(get_settings(), "ai_circuit_breaker_enabled", False))


def _client(client: Any = None):
    if client is not None:
        return client
    from app.common.redis_client import get_redis

    return get_redis()


async def breaker_is_open(tenant_id: int | None, client: Any = None) -> bool:
    if tenant_id is None or not breaker_enabled():
        return False
    c = _client(client)
    if c is None:
        return False
    try:
        return bool(await c.get(breaker_key(tenant_id)))
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai circuit breaker read failed: %s", exc)
        return False


async def record_failure(tenant_id: int | None, client: Any = None) -> bool:
    """Count one failure; returns True when this call opened the breaker."""
    if tenant_id is None or not breaker_enabled():
        return False
    c = _client(client)
    if c is None:
        return False
    s = get_settings()
    threshold = max(1, int(s.ai_circuit_breaker_failures))
    window = max(10, int(s.ai_circuit_breaker_open_seconds))
    try:
        n = int(await c.incr(_fails_key(tenant_id)))
        if n == 1:
            await c.expire(_fails_key(tenant_id), window)
        if n >= threshold:
            await c.set(breaker_key(tenant_id), "open", ex=window)
            await c.delete(_fails_key(tenant_id))
            logger.warning("ai circuit breaker opened tenant_id=%s", tenant_id)
            return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai circuit breaker write failed: %s", exc)
    return False


async def record_success(tenant_id: int | None, client: Any = None) -> None:
    if tenant_id is None or not breaker_enabled():
        return
    c = _client(client)
    if c is None:
        return
    try:
        await c.delete(_fails_key(tenant_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai circuit breaker reset failed: %s", exc)


def tenant_id_from_log_context(log_context: dict[str, Any] | None) -> int | None:
    raw = (log_context or {}).get("tenant_id")
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None
