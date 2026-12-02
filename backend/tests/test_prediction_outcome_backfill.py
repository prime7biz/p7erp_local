"""Wave 2: prediction outcome backfill for MFG delivery forecasts.

Run: docker compose exec -T backend pytest tests/test_prediction_outcome_backfill.py -q
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models.ai_tool import AiPredictionLog
from app.modules.ai_tool.prediction_log import CAPABILITY_MFG_DELIVERY, ENTITY_ORDER
from app.modules.ai_tool.prediction_outcome_service import (
    _actual_for_order,
    backfill_mfg_delivery_outcomes,
)
from tests.go_live_fixtures import seed_inventory_chain
from tests.merch_fixtures import create_customer, create_garment_style, create_quotation_and_order


def test_actual_for_order_requires_terminal_pipeline():
    class O:
        pipeline_status = "IN_PROGRESS"
        completed_at = datetime(2026, 5, 1)
        delivery_date = date(2026, 4, 20)

    assert _actual_for_order(O()) is None
    O.pipeline_status = "SHIPPED"
    assert _actual_for_order(O()) == date(2026, 5, 1)


@pytest.mark.asyncio
async def test_backfill_records_on_time_outcome(db_session_integration):
    db = db_session_integration
    tenant, _user, _wh, _vendor, _item = await seed_inventory_chain(db)
    flags = dict(tenant.feature_flags or {})
    flags["ai_prediction_log_v1"] = True
    tenant.feature_flags = flags

    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    _q, order = await create_quotation_and_order(db, tenant, customer, style)
    target = date.today() - timedelta(days=5)
    order.delivery_date = target
    order.pipeline_status = "SHIPPED"
    order.completed_at = datetime.combine(target - timedelta(days=1), datetime.min.time())

    db.add(
        AiPredictionLog(
            tenant_id=tenant.id,
            capability=CAPABILITY_MFG_DELIVERY,
            entity_type=ENTITY_ORDER,
            entity_id=order.id,
            predicted_at=datetime.utcnow(),
            prediction_date=date.today() - timedelta(days=20),
            model_version="test",
            prediction_json={"order_id": order.id, "target_date": target.isoformat(), "band": "AT_RISK"},
            outcome_json=None,
            outcome_at=None,
        )
    )
    await db.commit()

    out = await backfill_mfg_delivery_outcomes(db, tenant_id=tenant.id, feature_flags=flags)
    await db.commit()
    assert out["updated"] == 1

    row = (
        await db.execute(
            select(AiPredictionLog).where(
                AiPredictionLog.tenant_id == tenant.id,
                AiPredictionLog.entity_id == order.id,
            )
        )
    ).scalar_one()
    assert row.outcome_at is not None
    assert row.outcome_json["on_time"] is True
    assert row.outcome_json["actual_date"] == (target - timedelta(days=1)).isoformat()


@pytest.mark.asyncio
async def test_backfill_skips_when_flag_off(db_session_integration):
    db = db_session_integration
    tenant, _user, _wh, _vendor, _item = await seed_inventory_chain(db)
    flags = dict(tenant.feature_flags or {})
    flags.pop("ai_prediction_log_v1", None)
    tenant.feature_flags = flags
    await db.commit()
    out = await backfill_mfg_delivery_outcomes(db, tenant_id=tenant.id, feature_flags=flags)
    assert out["skipped"] is True
