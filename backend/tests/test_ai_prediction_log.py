"""P1-1: ai_prediction_log (flag OFF, worker mirror, accuracy GET)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.common import tenant_feature_keys as fk
from app.common.auth import create_access_token
from app.database import get_db
from app.main import app
from app.models.ai_tool import AiPredictionLog
from app.modules.ai_tool.prediction_log import (
    CAPABILITY_COMPLETION_FORECAST,
    CAPABILITY_MFG_DELIVERY,
    accuracy_summary,
    compute_delivery_mae,
    delivery_error_days,
    mirror_completion_order_forecasts,
    mirror_mfg_delivery_forecasts,
    record_outcome,
    record_prediction,
    sanitize_prediction_json,
)
from app.modules.mfg_intelligence.delivery_forecast_service import MODEL_VERSION
from app.modules.mfg_planning.predictive_writer import upsert_snapshots
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import create_customer, create_garment_style, create_quotation_and_order


def test_ai_prediction_log_flag_strict_and_not_default_on():
    assert fk.AI_PREDICTION_LOG_V1 not in fk.DEFAULT_ON_FEATURE_FLAGS
    for flags in (None, {}, {fk.AI_PREDICTION_LOG_V1: False}, {fk.AI_PREDICTION_LOG_V1: "true"}):
        assert fk.is_ai_prediction_log_v1_enabled(flags) is False
    assert fk.is_ai_prediction_log_v1_enabled({fk.AI_PREDICTION_LOG_V1: True}) is True


def test_ai_prediction_log_json_no_pii():
    cleaned = sanitize_prediction_json(
        {
            "order_id": 9,
            "band": "AT_RISK",
            "customer_name": "Secret Buyer",
            "vendor_name": "Secret Vendor",
            "p50_date": date(2026, 12, 1),
            "on_time_probability": "0.55",
            "reason_codes": ["LATE_MATERIAL"],
        }
    )
    assert cleaned["order_id"] == 9
    assert cleaned["band"] == "AT_RISK"
    assert cleaned["p50_date"] == "2026-12-01"
    assert "customer_name" not in cleaned
    assert "vendor_name" not in cleaned


@pytest.mark.asyncio
async def test_ai_prediction_log_flag_off_noop(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_prediction_log_v1": False}
    await db.flush()
    row = await record_prediction(
        db,
        tenant_id=tenant.id,
        capability=CAPABILITY_MFG_DELIVERY,
        entity_type="order",
        entity_id=1,
        prediction_date=date.today(),
        model_version=MODEL_VERSION,
        prediction={"order_id": 1, "band": "ON_TRACK"},
        feature_flags=tenant.feature_flags,
    )
    assert row is None
    # Omitting flags must also fail closed (security finding).
    omitted = await record_prediction(
        db,
        tenant_id=tenant.id,
        capability=CAPABILITY_MFG_DELIVERY,
        entity_type="order",
        entity_id=2,
        prediction_date=date.today(),
        model_version=MODEL_VERSION,
        prediction={"order_id": 2, "band": "ON_TRACK"},
        feature_flags=None,
    )
    assert omitted is None
    assert (
        await db.execute(select(AiPredictionLog).where(AiPredictionLog.tenant_id == tenant.id))
    ).scalars().all() == []


@pytest.mark.asyncio
async def test_ai_prediction_log_upsert_per_day(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    flags = {**(tenant.feature_flags or {}), "ai_prediction_log_v1": True}
    tenant.feature_flags = flags
    await db.flush()
    today = date.today()
    first = await record_prediction(
        db,
        tenant_id=tenant.id,
        capability=CAPABILITY_MFG_DELIVERY,
        entity_type="order",
        entity_id=42,
        prediction_date=today,
        model_version=MODEL_VERSION,
        prediction={"order_id": 42, "band": "ON_TRACK"},
        feature_flags=flags,
    )
    await db.commit()
    second = await record_prediction(
        db,
        tenant_id=tenant.id,
        capability=CAPABILITY_MFG_DELIVERY,
        entity_type="order",
        entity_id=42,
        prediction_date=today,
        model_version=MODEL_VERSION,
        prediction={"order_id": 42, "band": "AT_RISK"},
        feature_flags=flags,
    )
    await db.commit()
    assert first is not None and second is not None
    assert first.id == second.id
    rows = (
        await db.execute(
            select(AiPredictionLog).where(
                AiPredictionLog.tenant_id == tenant.id,
                AiPredictionLog.entity_id == 42,
            )
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].prediction_json.get("band") == "AT_RISK"


@pytest.mark.asyncio
async def test_ai_prediction_log_cross_tenant(db_session_integration):
    db = db_session_integration
    tenant_a, _, _ = await create_admin_tenant_with_user(db)
    tenant_b, _, _ = await create_admin_tenant_with_user(db)
    flags_a = {**(tenant_a.feature_flags or {}), "ai_prediction_log_v1": True}
    tenant_a.feature_flags = flags_a
    await db.flush()
    await record_prediction(
        db,
        tenant_id=tenant_a.id,
        capability=CAPABILITY_MFG_DELIVERY,
        entity_type="order",
        entity_id=7,
        prediction_date=date.today(),
        model_version=MODEL_VERSION,
        prediction={"order_id": 7, "band": "ON_TRACK"},
        feature_flags=flags_a,
    )
    await db.commit()
    summary_b = await accuracy_summary(db, tenant_id=tenant_b.id, capability=CAPABILITY_MFG_DELIVERY)
    assert summary_b["prediction_count"] == 0
    foreign = (
        await db.execute(
            select(AiPredictionLog).where(
                AiPredictionLog.tenant_id == tenant_b.id,
                AiPredictionLog.entity_id == 7,
            )
        )
    ).scalars().all()
    assert foreign == []


@pytest.mark.asyncio
async def test_ai_prediction_log_same_day_repredict_keeps_outcome(db_session_integration):
    """SEC-P11-02: a same-day re-predict must not clear an outcome already recorded."""
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    flags = {**(tenant.feature_flags or {}), "ai_prediction_log_v1": True}
    tenant.feature_flags = flags
    await db.flush()
    today = date.today()
    await record_prediction(
        db,
        tenant_id=tenant.id,
        capability=CAPABILITY_MFG_DELIVERY,
        entity_type="order",
        entity_id=55,
        prediction_date=today,
        model_version=MODEL_VERSION,
        prediction={"order_id": 55, "band": "ON_TRACK"},
        feature_flags=flags,
    )
    await db.flush()
    outcome_row = await record_outcome(
        db,
        tenant_id=tenant.id,
        capability=CAPABILITY_MFG_DELIVERY,
        entity_type="order",
        entity_id=55,
        outcome={"actual_date": today.isoformat(), "on_time": True},
        feature_flags=flags,
    )
    assert outcome_row is not None
    await db.flush()
    await record_prediction(
        db,
        tenant_id=tenant.id,
        capability=CAPABILITY_MFG_DELIVERY,
        entity_type="order",
        entity_id=55,
        prediction_date=today,
        model_version=MODEL_VERSION,
        prediction={"order_id": 55, "band": "AT_RISK"},
        feature_flags=flags,
    )
    await db.flush()
    row = (
        await db.execute(
            select(AiPredictionLog).where(
                AiPredictionLog.tenant_id == tenant.id,
                AiPredictionLog.entity_id == 55,
            )
        )
    ).scalar_one()
    await db.refresh(row)
    assert row.outcome_json == {"actual_date": today.isoformat(), "on_time": True}
    assert row.outcome_at is not None
    assert row.prediction_json.get("band") == "AT_RISK"


@pytest.mark.asyncio
async def test_ai_prediction_log_writer_via_upsert_snapshots(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        "ai_prediction_log_v1": True,
        "manufacturing_intelligence_v1": True,
        "mfg_predictive_intelligence_v1": True,
    }
    await db.flush()
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    _, order = await create_quotation_and_order(db, tenant, customer, style)
    await db.commit()

    today = date.today()
    forecasts = [
        {
            "order_id": order.id,
            "band": "AT_RISK",
            "p50_date": today + timedelta(days=10),
            "p80_date": today + timedelta(days=12),
            "p90_date": today + timedelta(days=14),
            "target_date": today + timedelta(days=11),
            "on_time_probability": 0.4,
            "efficiency_source": "LINE",
            "lateness_source": "UNKNOWN",
            "confidence": "LOW",
            "reason_codes": ["TEST"],
            "inputs_hash": "abc",
        }
    ]
    n = await upsert_snapshots(db, tenant.id, forecasts, today=today)
    await db.commit()
    assert n == 1
    logs = (
        await db.execute(
            select(AiPredictionLog).where(
                AiPredictionLog.tenant_id == tenant.id,
                AiPredictionLog.capability == CAPABILITY_MFG_DELIVERY,
                AiPredictionLog.entity_id == order.id,
            )
        )
    ).scalars().all()
    assert len(logs) == 1
    assert logs[0].model_version == MODEL_VERSION
    assert "customer_name" not in (logs[0].prediction_json or {})


def _auth_headers(user, tenant) -> dict[str, str]:
    token = create_access_token(
        user.id, tenant_id=tenant.id, session_version=user.auth_session_version
    )
    return {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}


@pytest.mark.asyncio
async def test_ai_prediction_log_accuracy_http_auth(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_prediction_log_v1": True}
    await db.flush()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            bare = await ac.get("/api/v1/ai-tool/accuracy")
            assert bare.status_code in (401, 403)

            ok = await ac.get("/api/v1/ai-tool/accuracy", headers=_auth_headers(user, tenant))
            assert ok.status_code == 200
            body = ok.json()
            assert body.get("enabled") is True
            assert "prediction_count" in body

            tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_prediction_log_v1": False}
            await db.flush()
            off = await ac.get("/api/v1/ai-tool/accuracy", headers=_auth_headers(user, tenant))
            assert off.status_code == 200
            assert off.json().get("enabled") is False
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_mirror_helper_counts(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    flags = {**(tenant.feature_flags or {}), "ai_prediction_log_v1": True}
    written = await mirror_mfg_delivery_forecasts(
        db,
        tenant_id=tenant.id,
        forecasts=[{"order_id": 99, "band": "ON_TRACK", "target_date": date.today()}],
        today=date.today(),
        model_version=MODEL_VERSION,
        feature_flags=flags,
    )
    await db.commit()
    assert written == 1


def test_completion_forecast_mirror_worker_requires_both_flags():
    """Celery skip gate: both prediction-log and completion-forecast must be strict true."""
    from app.workers.completion_forecast_mirror_worker import _flags_enabled

    assert _flags_enabled({}) is False
    assert _flags_enabled({"ai_prediction_log_v1": True}) is False
    assert _flags_enabled({"completion_forecast_v1": True}) is False
    assert _flags_enabled({"ai_prediction_log_v1": "true", "completion_forecast_v1": True}) is False
    assert _flags_enabled({"ai_prediction_log_v1": True, "completion_forecast_v1": True}) is True


@pytest.mark.asyncio
async def test_mirror_completion_order_forecasts(db_session_integration):
    """P1-4: EWMA completion forecasts map onto p50/target for MAE reuse."""
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    flags = {**(tenant.feature_flags or {}), "ai_prediction_log_v1": True}
    today = date.today()
    end = today + timedelta(days=8)
    target = today + timedelta(days=5)
    written = await mirror_completion_order_forecasts(
        db,
        tenant_id=tenant.id,
        forecasts=[
            {
                "order_id": 501,
                "forecast_end_date": end,
                "shipment_target_date": target,
                "delay_days": 3,
                "status": "LATE",
            }
        ],
        today=today,
        model_version="ewma_v1",
        feature_flags=flags,
    )
    await db.commit()
    assert written == 1
    row = (
        await db.execute(
            select(AiPredictionLog).where(
                AiPredictionLog.tenant_id == tenant.id,
                AiPredictionLog.capability == CAPABILITY_COMPLETION_FORECAST,
                AiPredictionLog.entity_id == 501,
            )
        )
    ).scalar_one()
    assert row.prediction_json.get("p50_date") == end.isoformat()
    assert row.prediction_json.get("target_date") == target.isoformat()
    assert row.prediction_json.get("status") == "LATE"

    # Flag off → no-op
    written_off = await mirror_completion_order_forecasts(
        db,
        tenant_id=tenant.id,
        forecasts=[{"order_id": 502, "forecast_end_date": end, "shipment_target_date": target}],
        today=today,
        model_version="ewma_v1",
        feature_flags={**(flags or {}), "ai_prediction_log_v1": False},
    )
    assert written_off == 0


def test_delivery_error_days_prefers_p50_over_target():
    pred = {"p50_date": "2026-12-01", "target_date": "2026-11-20"}
    out = {"actual_date": "2026-12-04", "on_time": False}
    assert delivery_error_days(pred, out) == 3
    assert delivery_error_days({"target_date": "2026-12-01"}, {"actual_date": "2026-11-28"}) == -3
    assert delivery_error_days({"p50_date": "bad"}, {"actual_date": "2026-12-01"}) is None


def test_compute_delivery_mae_unit():
    class _Row:
        def __init__(self, prediction_json, outcome_json):
            self.prediction_json = prediction_json
            self.outcome_json = outcome_json

    rows = [
        _Row({"p50_date": "2026-12-01"}, {"actual_date": "2026-12-03", "on_time": False}),
        _Row({"target_date": "2026-12-10"}, {"actual_date": "2026-12-10", "on_time": True}),
        _Row({"band": "ON_TRACK"}, {"on_time": True}),  # no dated pair → skipped for MAE
    ]
    block = compute_delivery_mae(rows)  # type: ignore[arg-type]
    assert block["error_sample_count"] == 2
    assert block["mae_days"] == 1.0  # (|2| + |0|) / 2
    assert block["mean_error_days"] == 1.0
    assert block["on_time_sample_count"] == 3
    assert block["on_time_pct"] == pytest.approx(66.67)


@pytest.mark.asyncio
async def test_accuracy_summary_includes_mae(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    flags = {**(tenant.feature_flags or {}), "ai_prediction_log_v1": True}
    tenant.feature_flags = flags
    await db.flush()
    today = date.today()
    target = today - timedelta(days=5)
    actual = today - timedelta(days=2)
    await record_prediction(
        db,
        tenant_id=tenant.id,
        capability=CAPABILITY_MFG_DELIVERY,
        entity_type="order",
        entity_id=701,
        prediction_date=today,
        model_version=MODEL_VERSION,
        prediction={"order_id": 701, "band": "AT_RISK", "p50_date": target.isoformat()},
        feature_flags=flags,
    )
    await record_outcome(
        db,
        tenant_id=tenant.id,
        capability=CAPABILITY_MFG_DELIVERY,
        entity_type="order",
        entity_id=701,
        outcome={"actual_date": actual.isoformat(), "on_time": False},
        feature_flags=flags,
    )
    await db.flush()
    summary = await accuracy_summary(db, tenant_id=tenant.id, capability=CAPABILITY_MFG_DELIVERY)
    assert summary["outcome_count"] == 1
    assert summary["mae_days"] == 3.0
    assert summary["error_sample_count"] == 1
    assert summary["on_time_pct"] == 0.0
    assert "MAE" in (summary.get("metric_note") or "")
