"""P2-11: chat response cache (I6) and SSE helpers / stream flag (I5)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.common.tenant_feature_keys import (
    AI_CHAT_RESPONSE_CACHE_V1,
    AI_CHAT_STREAMING_V1,
    DEFAULT_ON_FEATURE_FLAGS,
    is_ai_chat_response_cache_v1_enabled,
    is_ai_chat_streaming_v1_enabled,
)
from app.modules.ai_tool import response_cache as cache
from app.modules.ai_tool import service


def test_stream_and_cache_flags_are_strict_and_default_off():
    assert AI_CHAT_RESPONSE_CACHE_V1 not in DEFAULT_ON_FEATURE_FLAGS
    assert AI_CHAT_STREAMING_V1 not in DEFAULT_ON_FEATURE_FLAGS
    assert is_ai_chat_response_cache_v1_enabled({}) is False
    assert is_ai_chat_response_cache_v1_enabled({AI_CHAT_RESPONSE_CACHE_V1: "true"}) is False
    assert is_ai_chat_response_cache_v1_enabled({AI_CHAT_RESPONSE_CACHE_V1: True}) is True
    assert is_ai_chat_streaming_v1_enabled({AI_CHAT_STREAMING_V1: True}) is True
    assert is_ai_chat_streaming_v1_enabled({AI_CHAT_STREAMING_V1: False}) is False


def test_cache_key_includes_tenant_and_differs_by_payload():
    a = cache.chat_rewrite_cache_key(1, {"draft_reply": "hello", "intent": "x"})
    b = cache.chat_rewrite_cache_key(2, {"draft_reply": "hello", "intent": "x"})
    c = cache.chat_rewrite_cache_key(1, {"draft_reply": "other", "intent": "x"})
    assert a.startswith("ai:chat-rewrite:1:")
    assert a != b and a != c


def test_agent_answer_cache_key_is_user_and_tenant_scoped():
    a = cache.agent_answer_cache_key(
        tenant_id=1, user_id=10, model="m", prompt="How do I create a PO?"
    )
    b = cache.agent_answer_cache_key(
        tenant_id=2, user_id=10, model="m", prompt="How do I create a PO?"
    )
    c = cache.agent_answer_cache_key(
        tenant_id=1, user_id=11, model="m", prompt="How do I create a PO?"
    )
    d = cache.agent_answer_cache_key(
        tenant_id=1, user_id=10, model="m", prompt="How do I post a voucher?"
    )
    assert a.startswith("ai:agent-answer:1:10:")
    assert a != b and a != c and a != d


@pytest.mark.asyncio
async def test_local_cache_round_trip_and_miss(monkeypatch):
    cache.clear_local_chat_rewrite_cache_for_tests()
    monkeypatch.setattr(cache, "get_redis", lambda: None)
    key = cache.chat_rewrite_cache_key(9, {"draft_reply": "abc"})
    assert await cache.get_cached_chat_rewrite(key) is None
    await cache.set_cached_chat_rewrite(key, "rewritten answer", ttl_seconds=60)
    assert await cache.get_cached_chat_rewrite(key) == "rewritten answer"


@pytest.mark.asyncio
async def test_agent_loop_zero_tool_cache_hit_skips_model(monkeypatch, db_session_integration):
    """P2-11: identical zero-tool agent asks reuse the cache (no second model call)."""
    from app.config import get_settings
    from app.modules.ai_tool.agent import loop as agent_loop
    from app.modules.ai_tool.agent.catalog import AgentContext
    from tests.go_live_fixtures import create_admin_tenant_with_user

    cache.clear_local_chat_rewrite_cache_for_tests()
    monkeypatch.setattr(cache, "get_redis", lambda: None)
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_chat_response_cache_ttl_seconds", 120)
    monkeypatch.setattr(settings, "ai_agent_timeout_seconds", 30)
    monkeypatch.setattr(settings, "ai_agent_max_steps", 3)

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), AI_CHAT_RESPONSE_CACHE_V1: True}
    await db.flush()

    calls = {"n": 0}

    async def fake_post(body, timeout):
        calls["n"] += 1
        return {
            "choices": [{"message": {"content": "Use Purchase Orders to create a PO.", "tool_calls": []}}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7},
        }

    monkeypatch.setattr(agent_loop, "_post_chat", fake_post)
    monkeypatch.setattr(agent_loop, "openai_tool_specs", lambda _t: [])
    monkeypatch.setattr(
        "app.modules.ai_tool.agent.tutorial_search.looks_like_howto",
        lambda _p: False,
    )

    ctx = AgentContext(db=db, tenant=tenant, user=user, session_id=1, message_id=None, request_id="c1")
    first = await agent_loop._run_loop(
        ctx, model="test-model", prompt="How do I create a purchase order?", history=[], screen_ctx=None
    )
    assert first is not None and first.answered and first.from_cache is False
    assert calls["n"] == 1

    second = await agent_loop._run_loop(
        ctx, model="test-model", prompt="How do I create a purchase order?", history=[], screen_ctx=None
    )
    assert second is not None and second.from_cache is True
    assert second.text == first.text
    assert calls["n"] == 1  # no second model call

    # Multi-tool answers are not written: simulate a tool-call first step then answer.
    calls["n"] = 0
    step = {"n": 0}

    async def fake_post_with_tools(body, timeout):
        step["n"] += 1
        calls["n"] += 1
        if step["n"] == 1:
            return {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "function": {"name": "get_dashboard_summary", "arguments": "{}"},
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            }
        return {
            "choices": [{"message": {"content": "Dashboard says 3 open orders.", "tool_calls": []}}],
            "usage": {"prompt_tokens": 8, "completion_tokens": 4},
        }

    async def fake_execute(ctx, name, raw_args, *, timeout):
        from app.modules.ai_tool.schemas import AiToolInvocationResult

        return (
            AiToolInvocationResult(
                tool_name=name,
                status="SUCCESS",
                summary="ok",
                source_area="dashboard",
                data={"open_orders": 3},
            ),
            [],
        )

    monkeypatch.setattr(agent_loop, "_post_chat", fake_post_with_tools)
    monkeypatch.setattr(agent_loop, "execute_tool_call", fake_execute)
    monkeypatch.setattr(
        agent_loop,
        "openai_tool_specs",
        lambda _t: [{"type": "function", "function": {"name": "get_dashboard_summary", "parameters": {}}}],
    )

    toolish = await agent_loop._run_loop(
        ctx, model="test-model", prompt="How many open orders?", history=[], screen_ctx=None
    )
    assert toolish is not None and toolish.tool_calls >= 1 and toolish.from_cache is False
    assert calls["n"] == 2

    # Same prompt again still hits the model (not cached) because tools were used.
    step["n"] = 0
    again = await agent_loop._run_loop(
        ctx, model="test-model", prompt="How many open orders?", history=[], screen_ctx=None
    )
    assert again is not None and again.from_cache is False
    assert calls["n"] == 4


def test_sse_helpers_format_and_chunk():
    block = service.format_sse("token", {"text": "Hi"})
    assert block.startswith("event: token\n")
    assert '"text": "Hi"' in block
    assert block.endswith("\n\n")
    # size below 8 is raised to 8 (minimum step)
    assert service.chunk_text_for_sse("abcdefghij", size=4) == ["abcdefgh", "ij"]
    assert service.chunk_text_for_sse("abcdefghijklmnop", size=8) == ["abcdefgh", "ijklmnop"]
    assert service.chunk_text_for_sse("") == []


def test_parse_openrouter_stream_delta():
    """P2-11: provider stream=True delta parser (no network)."""
    from app.modules.ai_tool.llm_provider.openrouter_client import parse_openrouter_stream_delta

    assert parse_openrouter_stream_delta('data: {"choices":[{"delta":{"content":"Hi"}}]}') == "Hi"
    assert parse_openrouter_stream_delta('data: [DONE]') is None
    assert parse_openrouter_stream_delta(": ping") is None
    assert parse_openrouter_stream_delta('data: {"choices":[{"delta":{}}]}') is None
    assert parse_openrouter_stream_delta("not-json") is None


@pytest.mark.asyncio
async def test_assistant_text_with_llm_live_deltas(monkeypatch):
    """P2-11: on_llm_delta receives OpenRouter stream chunks; non-stream path never streams."""
    from app.modules.ai_tool import service as svc
    from app.modules.ai_tool.llm_provider.openrouter_provider import OpenRouterLlmProvider
    from app.modules.ai_tool.schemas import AiToolInvocationResult

    deltas: list[str] = []

    async def fake_stream(*, messages, **kwargs):
        for part in ("Hello", " world", " from stream."):
            yield part

    class StreamProvider(OpenRouterLlmProvider):
        async def generate(self, prompt: str) -> str:
            raise AssertionError("non-stream generate must not run when on_llm_delta is set")

    monkeypatch.setattr(svc, "get_response_llm_provider", lambda: StreamProvider())
    monkeypatch.setattr(
        "app.modules.ai_tool.llm_provider.openrouter_client.openrouter_chat_completion_stream",
        fake_stream,
    )
    monkeypatch.setattr(svc, "redact_pii_for_external_provider", lambda s: s)
    monkeypatch.setattr(svc, "build_tenant_system_prompt_line", lambda t: "tenant")

    async def on_delta(text: str) -> None:
        deltas.append(text)

    text = await svc._assistant_text_with_llm(
        "summarise",
        [
            AiToolInvocationResult(
                tool_name="get_dashboard_summary",
                status="SUCCESS",
                summary="Orders are fine today with enough detail.",
                source_area="dashboard",
                data={},
            )
        ],
        "dashboard_query",
        False,
        on_llm_delta=on_delta,
    )
    assert deltas == ["Hello", " world", " from stream."]
    assert "Hello" in text and "stream" in text

    # Without on_llm_delta, stream helper is unused (provider.generate path).
    calls = {"n": 0}

    class GenProvider(OpenRouterLlmProvider):
        async def generate(self, prompt: str) -> str:
            calls["n"] += 1
            return "A long enough rewritten answer without streaming tokens."

    monkeypatch.setattr(svc, "get_response_llm_provider", lambda: GenProvider())
    out = await svc._assistant_text_with_llm(
        "summarise",
        [
            AiToolInvocationResult(
                tool_name="get_dashboard_summary",
                status="SUCCESS",
                summary="Orders are fine today with enough detail.",
                source_area="dashboard",
                data={},
            )
        ],
        "dashboard_query",
        False,
        on_llm_delta=None,
    )
    assert calls["n"] == 1
    assert "rewritten" in out


@pytest.mark.asyncio
async def test_assistant_rewrite_skips_llm_on_cache_hit(monkeypatch):
    """When cache flag is ON and a hit exists, never call the LLM provider."""
    from app.config import get_settings
    from app.modules.ai_tool import service as svc

    cache.clear_local_chat_rewrite_cache_for_tests()
    monkeypatch.setattr(cache, "get_redis", lambda: None)
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_chat_response_cache_ttl_seconds", 120)

    calls = {"n": 0}

    class FakeProvider:
        async def generate(self, prompt: str) -> str:
            calls["n"] += 1
            return "A long enough rewritten answer for the cache path."

    # Not a StubLlmProvider so rewrite path runs; not OpenRouter either.
    monkeypatch.setattr(svc, "get_response_llm_provider", lambda: FakeProvider())
    monkeypatch.setattr(svc, "StubLlmProvider", type("NotStub", (), {}))

    tenant = SimpleNamespace(id=42, feature_flags={AI_CHAT_RESPONSE_CACHE_V1: True}, name="T")
    payload_seed = {
        "user_prompt": "q",
        "draft_reply": svc._assistant_text([], "help_request", False),
        "tool_results": [],
    }
    key = cache.chat_rewrite_cache_key(42, payload_seed)
    await cache.set_cached_chat_rewrite(key, "FROM_CACHE", ttl_seconds=60)

    out = await svc._assistant_text_with_llm("q", [], "help_request", False, tenant=tenant)
    assert out == "FROM_CACHE"
    assert calls["n"] == 0


@pytest.mark.asyncio
async def test_stream_endpoint_404_when_flag_off(db_session_integration):
    from httpx import ASGITransport, AsyncClient

    from app.common.auth import create_access_token, get_current_user
    from app.common.tenant import require_tenant
    from app.database import get_db
    from app.main import app
    from tests.go_live_fixtures import create_admin_tenant_with_user

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    await db.commit()

    async def o_db():
        yield db

    async def o_user():
        return user

    async def o_tenant():
        return tenant

    app.dependency_overrides[get_db] = o_db
    app.dependency_overrides[get_current_user] = o_user
    app.dependency_overrides[require_tenant] = o_tenant
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            token = create_access_token(
                user.id, tenant_id=tenant.id, session_version=user.auth_session_version
            )
            r = await ac.post(
                "/api/v1/ai-tool/sessions/1/messages/stream",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)},
                json={"prompt": "hello"},
            )
            assert r.status_code == 404
    finally:
        for dep in (get_db, get_current_user, require_tenant):
            app.dependency_overrides.pop(dep, None)


class _StreamSession:
    """Stand-in for ``AsyncSessionLocal()`` that reuses the test session and does not close it."""

    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _chat_response(content: str):
    from datetime import datetime

    from app.modules.ai_tool.schemas import AiChatResponse, AiMessageResponse, AiSessionResponse

    now = datetime.utcnow()
    message = AiMessageResponse(
        id=2, session_id=1, role="assistant", content=content, content_json={"mode": "agent"}, created_at=now
    )
    user_message = AiMessageResponse(
        id=1, session_id=1, role="user", content="hello", content_json=None, created_at=now
    )
    session = AiSessionResponse(
        id=1,
        tenant_id=1,
        user_id=1,
        session_code="s",
        title=None,
        status="ACTIVE",
        provider=None,
        model_name=None,
        last_message_at=now,
        created_at=now,
        updated_at=now,
    )
    return AiChatResponse(
        session=session,
        user_message=user_message,
        assistant_message=message,
        detected_intent="help_request",
        confidence=0.5,
        request_id="abc",
    )


@pytest.mark.asyncio
async def test_stream_saves_answer_on_its_own_session(db_session_integration, monkeypatch):
    """The reply must be committed on a session the stream owns, then sent as SSE.

    Using the request session here used to detach Tenant mid-reply and leave the chat blank.
    """
    from httpx import ASGITransport, AsyncClient

    from app.common.auth import create_access_token, get_current_user
    from app.common.tenant import require_tenant
    from app.database import get_db
    from app.main import app
    from app.modules.ai_tool import service as ai_service
    from tests.go_live_fixtures import create_admin_tenant_with_user

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), AI_CHAT_STREAMING_V1: True}
    await db.commit()

    seen: dict = {}

    async def fake_prompt_checked(stream_db, **kwargs):
        seen["same_session"] = stream_db is db
        seen["prompt"] = kwargs.get("prompt")
        tenant_row = kwargs.get("tenant")
        seen["tenant_id"] = tenant_row.id
        return _chat_response("Orders are on track")

    monkeypatch.setattr(ai_service, "process_prompt", fake_prompt_checked)
    monkeypatch.setattr("app.database.AsyncSessionLocal", _StreamSession(db))

    async def o_db():
        yield db

    async def o_user():
        return user

    async def o_tenant():
        return tenant

    app.dependency_overrides[get_db] = o_db
    app.dependency_overrides[get_current_user] = o_user
    app.dependency_overrides[require_tenant] = o_tenant
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            token = create_access_token(
                user.id, tenant_id=tenant.id, session_version=user.auth_session_version
            )
            r = await ac.post(
                "/api/v1/ai-tool/sessions/1/messages/stream",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)},
                json={"prompt": "hello"},
            )
        assert r.status_code == 200
        assert "Orders are on track" in r.text
        assert "event: done" in r.text
        assert seen["same_session"] is True
        assert seen["tenant_id"] == tenant.id
        assert seen["prompt"] == "hello"
    finally:
        for dep in (get_db, get_current_user, require_tenant):
            app.dependency_overrides.pop(dep, None)


@pytest.mark.asyncio
async def test_stream_error_is_an_sse_event_not_a_crash(db_session_integration, monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from app.common.auth import create_access_token, get_current_user
    from app.common.tenant import require_tenant
    from app.database import get_db
    from app.main import app
    from app.modules.ai_tool import service as ai_service
    from tests.go_live_fixtures import create_admin_tenant_with_user

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), AI_CHAT_STREAMING_V1: True}
    await db.commit()

    async def boom(*_args, **_kwargs):
        raise RuntimeError("model down")

    monkeypatch.setattr(ai_service, "process_prompt", boom)
    monkeypatch.setattr("app.database.AsyncSessionLocal", _StreamSession(db))

    async def o_db():
        yield db

    async def o_user():
        return user

    async def o_tenant():
        return tenant

    app.dependency_overrides[get_db] = o_db
    app.dependency_overrides[get_current_user] = o_user
    app.dependency_overrides[require_tenant] = o_tenant
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            token = create_access_token(
                user.id, tenant_id=tenant.id, session_version=user.auth_session_version
            )
            r = await ac.post(
                "/api/v1/ai-tool/sessions/1/messages/stream",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)},
                json={"prompt": "hello"},
            )
        assert r.status_code == 200
        assert "event: error" in r.text
        assert "The assistant failed" in r.text
    finally:
        for dep in (get_db, get_current_user, require_tenant):
            app.dependency_overrides.pop(dep, None)
