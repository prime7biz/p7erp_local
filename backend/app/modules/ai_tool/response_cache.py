"""P2-11 / I6: short-lived cache for identical deterministic chat LLM rewrites.

Caches:
- Legacy natural-language rewrite of a rule-based draft (``_assistant_text_with_llm``).
- Agent final answers that used **zero** ERP tool calls (howto / pure LLM only).

Never caches agent multi-tool answers (live stock/finance numbers). Keys always include
``tenant_id`` (and ``user_id`` for agent). Redis when available, otherwise a small
in-process dictionary. Fail soft: Redis errors = miss / skip write.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any

from app.common.redis_client import get_redis

logger = logging.getLogger(__name__)

_LOCAL_MAX_ENTRIES = 1000
_local: dict[str, tuple[float, str]] = {}


def chat_rewrite_cache_key(tenant_id: int, payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]
    return f"ai:chat-rewrite:{int(tenant_id)}:{digest}"


def agent_answer_cache_key(
    *,
    tenant_id: int,
    user_id: int,
    model: str,
    prompt: str,
    screen_label: str | None = None,
) -> str:
    """Cache key for zero-tool agent answers (user-scoped; permissions differ by user)."""
    payload = {
        "model": (model or "").strip(),
        "prompt": (prompt or "").strip(),
        "screen": (screen_label or "").strip() or None,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]
    return f"ai:agent-answer:{int(tenant_id)}:{int(user_id)}:{digest}"


async def get_cached_chat_rewrite(key: str) -> str | None:
    client = get_redis()
    if client is not None:
        try:
            raw = await client.get(key)
            if raw is None:
                return None
            if isinstance(raw, bytes):
                return raw.decode("utf-8")
            return str(raw)
        except Exception as exc:  # noqa: BLE001 - cache must never break chat
            logger.warning("ai chat rewrite cache read failed: %s", exc)
    hit = _local.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    return None


async def set_cached_chat_rewrite(key: str, value: str, ttl_seconds: int) -> None:
    ttl = max(1, int(ttl_seconds))
    text = str(value)
    client = get_redis()
    if client is not None:
        try:
            await client.set(key, text, ex=ttl)
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("ai chat rewrite cache write failed: %s", exc)
    now = time.monotonic()
    if len(_local) >= _LOCAL_MAX_ENTRIES:
        for k in [k for k, (expires, _) in _local.items() if expires <= now]:
            _local.pop(k, None)
        if len(_local) >= _LOCAL_MAX_ENTRIES:
            _local.clear()
    _local[key] = (now + ttl, text)


def clear_local_chat_rewrite_cache_for_tests() -> None:
    """Test helper only."""
    _local.clear()
