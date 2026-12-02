"""Stable freemium plan codes and plan-managed feature flag keys."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

PLAN_CODE_FREE = "p7_free"
PLAN_CODE_BH_BUSINESS = "p7_bh_business"
PLAN_CODE_BH_PRO = "p7_bh_pro"
PLAN_CODE_FACTORY_OPS = "p7_factory_ops"

FREEMIUM_PLAN_CODES: frozenset[str] = frozenset(
    {PLAN_CODE_FREE, PLAN_CODE_BH_BUSINESS, PLAN_CODE_BH_PRO, PLAN_CODE_FACTORY_OPS}
)

PLAN_MANAGED_FEATURE_FLAG_KEYS: frozenset[str] = frozenset(
    {
        "commercial_freemium_v1",
        "trade_enabled",
        "commission_engine_enabled",
        "customer_portal_enabled",
        "customer_portal_quotations_enabled",
        "customer_portal_ai_qa_v1",
        "customer_notes_enabled",
        "supplier_portal_enabled",
        "financier_portal_enabled",
        "financier_financial_summary_enabled",
        "financier_projection_enabled",
        "external_portal_document_downloads_enabled",
    }
)

SNAPSHOT_PATH = Path(__file__).with_name("published_catalog_snapshot.json")


@lru_cache(maxsize=1)
def load_published_catalog_snapshot() -> dict[str, Any]:
    with SNAPSHOT_PATH.open(encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or "plans" not in data:
        raise RuntimeError("published_catalog_snapshot.json is invalid")
    return data


def snapshot_catalog_version() -> str:
    return str(load_published_catalog_snapshot().get("catalog_version") or "")
