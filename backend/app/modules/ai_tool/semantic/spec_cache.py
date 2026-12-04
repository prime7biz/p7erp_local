"""Enterprise AI Phase 2: exact-key analytical spec cache (Redis).

Rules:
- A hit needs the *exact* key (sha256 of the canonical spec incl. tenant + permission fingerprint). The
  stored entry repeats its key and is re-checked on read. Embedding similarity never authorizes a hit.
- On a miss the result is computed only for an allowlisted Metric Registry ``metric_id``.
- Redis down or missing = always a miss (cache must never break a query).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Awaitable, Callable

from app.modules.ai_tool.semantic.analytical_query_spec import AnalyticalQuerySpec, spec_cache_key

logger = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 300
MAX_TTL_SECONDS = 3600
MAX_PAYLOAD_BYTES = 200_000


def redis_key(spec: AnalyticalQuerySpec, module_version: int = 0) -> str:
    return f"p7:ai:spec:{int(spec.tenant_id or 0)}:v{int(module_version)}:{spec_cache_key(spec)}"


def _client():
    from app.common.redis_client import get_redis

    return get_redis()


async def get_cached(spec: AnalyticalQuerySpec, module_version: int = 0, client: Any = None) -> dict[str, Any] | None:
    key = redis_key(spec, module_version)
    client = client if client is not None else _client()
    if client is None:
        return None
    try:
        raw = await client.get(key)
        if raw is None:
            return None
        entry = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except Exception as exc:  # noqa: BLE001 - cache never breaks a query
        logger.warning("ai spec cache read failed: %s", exc)
        return None
    if not isinstance(entry, dict) or entry.get("key") != key:
        return None  # exact key match required
    result = entry.get("result")
    return result if isinstance(result, dict) else None


async def set_cached(
    spec: AnalyticalQuerySpec,
    result: dict[str, Any],
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    module_version: int = 0,
    client: Any = None,
) -> bool:
    key = redis_key(spec, module_version)
    client = client if client is not None else _client()
    if client is None:
        return False
    try:
        blob = json.dumps({"key": key, "result": result}, default=str)
        if len(blob) > MAX_PAYLOAD_BYTES:
            return False
        await client.set(key, blob, ex=max(1, min(int(ttl_seconds), MAX_TTL_SECONDS)))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai spec cache write failed: %s", exc)
        return False


async def get_or_compute(
    spec: AnalyticalQuerySpec,
    compute: Callable[[AnalyticalQuerySpec], Awaitable[dict[str, Any]]],
    *,
    allowed_metric_ids: frozenset[str],
    use_cache: bool = True,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    module_version: int = 0,
    client: Any = None,
) -> tuple[dict[str, Any], bool]:
    """Return ``(result, cache_hit)``. Raises ``ValueError`` for a metric outside the allowlist."""
    if spec.metric_id not in allowed_metric_ids:
        raise ValueError("metric_id is not in the Metric Registry")
    if use_cache:
        hit = await get_cached(spec, module_version, client)
        if hit is not None:
            return hit, True
    result = await compute(spec)
    if use_cache and isinstance(result, dict) and not result.get("blocked"):
        await set_cached(spec, result, ttl_seconds, module_version, client)
    return result, False
