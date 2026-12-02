"""P0-4: AI rate-limit + circuit-breaker paths (memory fallback; Redis optional)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.modules.ai_tool import guardrails as g
from app.modules.ai_tool.authz import is_fail_closed_tool_key


@pytest.mark.asyncio
async def test_memory_rate_limit_blocks_after_window_capacity(monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_rate_limit_heavy_per_window", 2)
    monkeypatch.setattr(get_settings(), "ai_rate_limit_window_seconds", 60)
    monkeypatch.setattr(g, "get_redis", lambda: None)
    g._rate_buckets.clear()

    key = "test-tenant:mcp:u:1"
    await g.enforce_route_rate_limit(key=key, category="heavy")
    await g.enforce_route_rate_limit(key=key, category="heavy")
    with pytest.raises(HTTPException) as exc:
        await g.enforce_route_rate_limit(key=key, category="heavy")
    assert exc.value.status_code == 429


@pytest.mark.asyncio
async def test_memory_circuit_opens_after_threshold(monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_circuit_breaker_failure_threshold", 2)
    monkeypatch.setattr(get_settings(), "ai_circuit_breaker_cooldown_seconds", 30)
    monkeypatch.setattr(g, "get_redis", lambda: None)
    g._breaker_state.clear()

    tool = "unit-test-tool"
    assert await g.should_block_circuit(tool) is False
    await g.record_circuit_failure(tool)
    assert await g.should_block_circuit(tool) is False
    await g.record_circuit_failure(tool)
    assert await g.should_block_circuit(tool) is True
    await g.record_circuit_success(tool)
    assert await g.should_block_circuit(tool) is False


def test_write_permission_keys_fail_closed_for_p0_pack():
    assert is_fail_closed_tool_key("ai.tools.merch.write") is True
    assert is_fail_closed_tool_key("ai.tools.inventory.write") is True
    assert is_fail_closed_tool_key("ai.tools.orders.read") is False
