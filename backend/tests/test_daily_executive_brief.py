"""P1-6 daily executive briefing (daily_executive_brief_v1, strict OFF): numeric guard, template, LLM gate.

Covers: guard pass and fail cases, date and percent handling, template bullets and links, the template always
passing its own guard, flag-off response with no audit row, LLM rewrite accepted, LLM rewrite rejected by the
guard (template shown), LLM not called without its flag, and tenant mismatch denied.
"""

from __future__ import annotations

import json

import pytest
from httpx import ASGITransport, AsyncClient

from app.common import tenant_feature_keys as fk
from app.common.auth import create_access_token
from app.database import get_db
from app.main import app
from app.modules.ai_tool.narrative_guard import check_numbers
from app.modules.dashboard import daily_brief_service as svc
from app.modules.dashboard.daily_brief_service import daily_facts, narrative_text, template_bullets
from tests.go_live_fixtures import create_admin_tenant_with_user

BRIEF_FLAG = fk.DAILY_EXECUTIVE_BRIEF_V1
LLM_FLAG = fk.DAILY_BRIEF_LLM_V1


def _facts(**over):
    base = {
        "as_of": "2026-12-01",
        "orders_on_record": 12,
        "orders_past_delivery_open": 0,
        "pending_approvals_total": 0,
        "open_downtime_events": 0,
        "open_trade_cases": 0,
    }
    base.update(over)
    return base


# ---------- guard (pure) ----------


def test_guard_accepts_numbers_that_are_in_the_facts():
    facts = _facts(orders_on_record=12, pending_approvals_total=3)
    res = check_numbers("You have 12 orders and 3 approvals. Date 2026-12-01.", facts)
    assert res.passed is True and res.unmatched == []


def test_guard_rejects_an_invented_number():
    res = check_numbers("You have 12 orders and 7 approvals.", _facts(orders_on_record=12))
    assert res.passed is False
    assert res.unmatched == ["7"]


def test_guard_handles_thousands_separators_and_rounding_to_displayed_places():
    facts = {"revenue_units": 1234.0, "ratio": 3.14159}
    assert check_numbers("Units 1,234 and ratio 3.1.", facts).passed is True
    assert check_numbers("Ratio 3.14.", facts).passed is True
    assert check_numbers("Ratio 3.2.", facts).passed is False


def test_guard_percent_matches_a_fraction_and_a_percent_fact():
    assert check_numbers("Overdue 12.5%.", {"share": 0.125}).passed is True
    assert check_numbers("Overdue 12.5%.", {"share": 12.5}).passed is True
    # 12.5% rounds to 13% at zero decimals (documented rule), so 14% is the clearly wrong case.
    assert check_numbers("Overdue 13%.", {"share": 0.125}).passed is True
    assert check_numbers("Overdue 14%.", {"share": 0.125}).passed is False


def test_guard_does_not_split_a_year_and_fails_empty_text():
    assert check_numbers("Year 2026.", {"as_of": "2026-12-01"}).passed is True
    assert check_numbers("Year 202.", {"as_of": "2026-12-01"}).passed is False
    empty = check_numbers("   ", {"n": 1})
    assert empty.passed is False and empty.checked == 0


def test_guard_ignores_non_numeric_facts_and_bools():
    res = check_numbers("Status ok.", {"flag": True, "name": "Acme", "none": None})
    assert res.passed is True and res.checked == 0


# ---------- template (pure) ----------


def test_zero_facts_give_the_all_clear_line_with_orders_link():
    bullets = template_bullets(_facts())
    assert [b["text"] for b in bullets] == [
        "Orders on record: 12.",
        "Nothing is overdue or waiting for action today.",
    ]
    assert bullets[0]["link"] == "/app/orders"


def test_singular_and_plural_wording():
    one = template_bullets(_facts(pending_approvals_total=1, orders_past_delivery_open=1))
    texts = [b["text"] for b in one]
    assert "1 approval waiting for action." in texts
    assert "1 open order past the delivery date." in texts
    many = template_bullets(_facts(open_trade_cases=2, open_downtime_events=4))
    texts = [b["text"] for b in many]
    assert "2 trade cases still open." in texts
    assert "4 machine downtime events still open." in texts


def test_template_is_capped_at_five_bullets_and_links_each_one():
    bullets = template_bullets(
        _facts(orders_past_delivery_open=2, pending_approvals_total=3, open_downtime_events=4, open_trade_cases=5)
    )
    assert len(bullets) == 5
    assert all(b["link"].startswith("/app/") for b in bullets)


@pytest.mark.parametrize(
    "facts",
    [
        _facts(),
        _facts(orders_past_delivery_open=7, pending_approvals_total=31, open_downtime_events=2, open_trade_cases=9),
        _facts(orders_on_record=0, orders_past_delivery_open=1, pending_approvals_total=1),
        _facts(orders_on_record=100000, open_trade_cases=1),
    ],
)
def test_template_text_always_passes_its_own_numeric_guard(facts):
    text = narrative_text(template_bullets(facts))
    assert check_numbers(text, facts).passed is True


def test_daily_facts_keeps_only_the_briefed_counts():
    snap = {
        "as_of": "2026-12-01",
        "active_orders": 3,
        "total_customers": 999,  # not briefed
        "orders_past_delivery_open": 1,
        "pending_approvals_total": 2,
        "open_downtime_events": 0,
        "open_trade_cases": 4,
    }
    facts = daily_facts(snap)
    assert "total_customers" not in facts
    assert facts["orders_on_record"] == 3 and facts["open_trade_cases"] == 4
    assert facts["as_of"] == "2026-12-01"


# ---------- endpoint (DB) ----------


def _set_flags(tenant, flags: dict) -> None:
    tenant.feature_flags = {**(tenant.feature_flags or {}), **flags}


async def _call(db, tenant, user, *, query: str = ""):
    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        token = create_access_token(user.id, tenant_id=user.tenant_id, session_version=user.auth_session_version)
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            return await ac.get(f"/api/v1/dashboard/ai/daily-brief{query}", headers=headers)
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_flag_off_returns_disabled_and_writes_no_audit(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    r = await _call(db, tenant, user)
    assert r.status_code == 200
    assert r.json() == {"enabled": False}
    from sqlalchemy import select

    from app.models.ai_tool import AiAuditLog

    rows = (
        await db.execute(
            select(AiAuditLog).where(AiAuditLog.tenant_id == tenant.id, AiAuditLog.action == "DAILY_EXECUTIVE_BRIEF")
        )
    ).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_flag_on_returns_guarded_template_with_audit(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant, {BRIEF_FLAG: True})
    await db.flush()
    called = []

    async def _should_not_run(*a, **k):
        called.append(1)
        return None

    monkeypatch.setattr(svc, "generate_text_for_tenant", _should_not_run)
    r = await _call(db, tenant, user)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is True
    assert body["narrative_source"] == "template"
    assert body["guard"]["passed"] is True
    assert body["llm_rejected"] is False
    assert called == []  # no rewrite asked
    assert body["bullets"] and all("link" in b for b in body["bullets"])
    assert check_numbers(body["narrative"], body["facts"]).passed is True
    from sqlalchemy import select

    from app.models.ai_tool import AiAuditLog

    rows = (
        await db.execute(
            select(AiAuditLog).where(AiAuditLog.tenant_id == tenant.id, AiAuditLog.action == "DAILY_EXECUTIVE_BRIEF")
        )
    ).scalars().all()
    assert len(rows) >= 1


@pytest.mark.asyncio
async def test_llm_rewrite_that_passes_the_guard_is_shown(db_session_integration, monkeypatch, memcache):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant, {BRIEF_FLAG: True, LLM_FLAG: True})
    await db.flush()

    async def _ok(db_, tenant_id, user_id, feature, prompt, **kw):
        assert feature == "daily_brief"
        facts_json = prompt.split("Facts JSON:\n", 1)[1].split("\n\nDraft:", 1)[0]
        facts = json.loads(facts_json)
        return f"- Orders on record: {facts['orders_on_record']}.\n- Briefing uses only the counts above."

    monkeypatch.setattr(svc, "generate_text_for_tenant", _ok)
    r = await _call(db, tenant, user, query="?rewrite=true")
    body = r.json()
    assert body["narrative_source"] == "llm"
    assert body["llm_rejected"] is False
    assert body["guard"]["passed"] is True


@pytest.mark.asyncio
async def test_llm_rewrite_with_an_invented_number_is_rejected_and_template_shown(
    db_session_integration, monkeypatch, memcache
):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant, {BRIEF_FLAG: True, LLM_FLAG: True})
    await db.flush()

    async def _bad(db_, tenant_id, user_id, feature, prompt, **kw):
        return "- You have 987 overdue orders, act now."

    monkeypatch.setattr(svc, "generate_text_for_tenant", _bad)
    r = await _call(db, tenant, user, query="?rewrite=true")
    body = r.json()
    assert body["narrative_source"] == "template"
    assert body["llm_rejected"] is True
    assert "987" not in body["narrative"]
    assert check_numbers(body["narrative"], body["facts"]).passed is True


@pytest.mark.asyncio
async def test_rewrite_is_ignored_when_llm_flag_is_off(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant, {BRIEF_FLAG: True})  # LLM flag stays off
    await db.flush()
    calls = []

    async def _spy(*a, **k):
        calls.append(1)
        return "- anything"

    monkeypatch.setattr(svc, "generate_text_for_tenant", _spy)
    r = await _call(db, tenant, user, query="?rewrite=true")
    assert r.json()["narrative_source"] == "template"
    assert calls == []


@pytest.mark.asyncio
async def test_user_from_another_tenant_is_denied(db_session_integration):
    db = db_session_integration
    tenant_a, user_a, _ = await create_admin_tenant_with_user(db)
    tenant_b, _user_b, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant_b, {BRIEF_FLAG: True})
    await db.flush()
    r = await _call(db, tenant_b, user_a)
    assert r.status_code == 403


# ---------- added after QA / security review ----------


def test_guard_fails_overlong_text_instead_of_truncating():
    # A bad number past the old 4000-character cut-off must not slip through unchecked.
    long_bad = "Orders on record: 12. " + ("a" * 4100) + " Overdue 987."
    res = check_numbers(long_bad, {"orders_on_record": 12})
    assert res.passed is False
    assert res.unmatched == ["<narrative too long>"]
    assert check_numbers("Orders on record: 12. " + ("a" * 3900), {"orders_on_record": 12}).passed is True


@pytest.fixture
def memcache(monkeypatch):
    """In-memory cache for the brief so tests never touch Redis or leak entries between runs."""
    store: dict[str, dict] = {}

    async def _get(key):
        return store.get(key)

    async def _set(key, value, ttl_seconds):
        store[key] = value

    monkeypatch.setattr(svc, "get_cached_ai_summary", _get)
    monkeypatch.setattr(svc, "set_cached_ai_summary", _set)
    return store


def _facts_from_prompt(prompt: str) -> dict:
    return json.loads(prompt.split("Facts JSON:\n", 1)[1].split("\n\nDraft:", 1)[0])


@pytest.mark.asyncio
async def test_llm_exception_falls_back_to_template_with_llm_error(db_session_integration, monkeypatch, memcache):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant, {BRIEF_FLAG: True, LLM_FLAG: True})
    await db.flush()

    async def _boom(*a, **k):
        raise RuntimeError("provider down")

    rollbacks = []

    async def _spy_rollback(session):
        # Stubbed: the test tenant is only flushed, so a real rollback would remove it. Production commits first.
        rollbacks.append(1)

    monkeypatch.setattr(svc, "generate_text_for_tenant", _boom)
    monkeypatch.setattr(svc, "safe_async_session_rollback", _spy_rollback)
    r = await _call(db, tenant, user, query="?rewrite=true")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["narrative_source"] == "template"
    assert body["llm_error"] is True
    assert body["llm_rejected"] is False
    assert rollbacks == [1]


@pytest.mark.asyncio
async def test_llm_output_over_the_size_bound_is_rejected(db_session_integration, monkeypatch, memcache):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant, {BRIEF_FLAG: True, LLM_FLAG: True})
    await db.flush()

    async def _long(db_, tenant_id, user_id, feature, prompt, **kw):
        n = _facts_from_prompt(prompt)["orders_on_record"]
        return f"- Orders on record: {n}.\n" + ("Filler text about the factory. " * 60)

    monkeypatch.setattr(svc, "generate_text_for_tenant", _long)
    body = (await _call(db, tenant, user, query="?rewrite=true")).json()
    assert body["narrative_source"] == "template"
    assert body["llm_rejected"] is True


@pytest.mark.asyncio
async def test_llm_output_with_too_many_bullet_lines_is_rejected(db_session_integration, monkeypatch, memcache):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant, {BRIEF_FLAG: True, LLM_FLAG: True})
    await db.flush()

    async def _many(db_, tenant_id, user_id, feature, prompt, **kw):
        n = _facts_from_prompt(prompt)["orders_on_record"]
        return "\n".join(f"- Orders on record: {n}." for _ in range(6))

    monkeypatch.setattr(svc, "generate_text_for_tenant", _many)
    body = (await _call(db, tenant, user, query="?rewrite=true")).json()
    assert body["narrative_source"] == "template"
    assert body["llm_rejected"] is True


@pytest.mark.asyncio
async def test_llm_output_with_a_date_is_rejected_because_dates_are_not_facts(
    db_session_integration, monkeypatch, memcache
):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant, {BRIEF_FLAG: True, LLM_FLAG: True})
    await db.flush()

    async def _dated(db_, tenant_id, user_id, feature, prompt, **kw):
        n = _facts_from_prompt(prompt)["orders_on_record"]
        return f"- On 2026-12-01 there were {n} orders."

    monkeypatch.setattr(svc, "generate_text_for_tenant", _dated)
    body = (await _call(db, tenant, user, query="?rewrite=true")).json()
    assert body["narrative_source"] == "template"
    assert body["llm_rejected"] is True


@pytest.mark.asyncio
async def test_accepted_llm_text_is_cached_so_the_second_call_skips_the_model(
    db_session_integration, monkeypatch, memcache
):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant, {BRIEF_FLAG: True, LLM_FLAG: True})
    await db.flush()
    calls = []

    async def _ok(db_, tenant_id, user_id, feature, prompt, **kw):
        calls.append(1)
        n = _facts_from_prompt(prompt)["orders_on_record"]
        return f"- Orders on record: {n}."

    monkeypatch.setattr(svc, "generate_text_for_tenant", _ok)
    first = (await _call(db, tenant, user, query="?rewrite=true")).json()
    second = (await _call(db, tenant, user, query="?rewrite=true")).json()
    assert first["narrative_source"] == "llm" and second["narrative_source"] == "llm"
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_rejected_llm_text_is_never_cached(db_session_integration, monkeypatch, memcache):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _set_flags(tenant, {BRIEF_FLAG: True, LLM_FLAG: True})
    await db.flush()
    calls = []

    async def _bad(db_, tenant_id, user_id, feature, prompt, **kw):
        calls.append(1)
        return "- You have 987 overdue orders."

    monkeypatch.setattr(svc, "generate_text_for_tenant", _bad)
    first = (await _call(db, tenant, user, query="?rewrite=true")).json()
    second = (await _call(db, tenant, user, query="?rewrite=true")).json()
    assert first["llm_rejected"] is True and second["llm_rejected"] is True
    assert len(calls) == 2
    assert memcache == {}  # nothing stored for a rejected rewrite
