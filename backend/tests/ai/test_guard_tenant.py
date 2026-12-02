"""P0-4 first slice: tenant guard unit tests (doc 07 T3 / T12 style).

Covers:
- ``tenant_scoped_query`` refuses SQL without a ``:tenant_id`` bind (T3)
- ``validate_tenant`` refuses missing / mismatched / zero tenant ids (T12)

Rate-limit, permission fail-closed and commit-gate coverage already live in
``tests/test_ai_wave0_screen_and_pi.py``, ``tests/test_ai_permissions_fail_closed.py``,
``tests/test_ai_approval_hardening.py`` and ``tests/test_ai_wave3_platform_guards.py``.
"""

from __future__ import annotations

import pytest

from app.modules.ai_tool.analysis.safe_query import tenant_scoped_query
from app.modules.mcp_server.tenant_guard import validate_tenant


@pytest.mark.asyncio
async def test_tenant_scoped_query_refuses_sql_without_tenant_bind():
    with pytest.raises(ValueError, match=":tenant_id"):
        await tenant_scoped_query(
            None,  # type: ignore[arg-type]  # never reaches the DB
            tenant_id=1,
            query_template="SELECT 1",
            params={},
        )


def test_validate_tenant_accepts_matching_positive_ids():
    ok, reason = validate_tenant(tool_tenant_id=7, context_tenant_id=7)
    assert ok is True and reason is None


def test_validate_tenant_rejects_missing_or_zero_or_mismatch():
    ok, reason = validate_tenant(tool_tenant_id=None, context_tenant_id=1)
    assert ok is False and reason

    ok, reason = validate_tenant(tool_tenant_id=0, context_tenant_id=1)
    assert ok is False and "positive" in (reason or "").lower()

    ok, reason = validate_tenant(tool_tenant_id=2, context_tenant_id=1)
    assert ok is False and "does not match" in (reason or "").lower()


def test_validate_tenant_without_context_still_requires_a_positive_id():
    ok, reason = validate_tenant(tool_tenant_id=3, context_tenant_id=None)
    assert ok is True and reason is None
    ok, reason = validate_tenant(tool_tenant_id="abc", context_tenant_id=None)
    assert ok is False and reason
