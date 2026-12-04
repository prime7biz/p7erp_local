"""Enterprise AI Phase 2: AnalyticalQuerySpec.

A small, validated description of "what the user wants to know". The model may *propose* a spec; the
server sets the tenant, checks the metric against the Metric Registry allowlist and runs only registered
compute functions. A spec never contains SQL.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = 1
MAX_ENTITY_IDS = 50
MAX_GROUP_BY = 5
MAX_FILTERS = 20
ALLOWED_AGGREGATIONS = frozenset({"sum", "avg", "min", "max", "count"})
ALLOWED_GROUP_BY = frozenset({"day", "week", "month", "customer", "style", "order", "line", "vendor", "item"})
ALLOWED_PERIODS = frozenset(
    {"today", "yesterday", "last_7_days", "last_30_days", "this_week", "this_month", "last_month", "ytd"}
)
_METRIC_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


class AnalyticalQuerySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: int | None = None  # server-set; a model-supplied value is overwritten by ``bind_tenant``
    metric_id: str
    intent: str = Field(default="describe", max_length=32)
    entity_ids: list[int] = Field(default_factory=list)
    date_from: date | None = None
    date_to: date | None = None
    period: str | None = None
    currency: str | None = Field(default=None, max_length=8)
    units: str | None = Field(default=None, max_length=16)
    filters: dict[str, Any] = Field(default_factory=dict)
    group_by: list[str] = Field(default_factory=list)
    aggregations: list[str] = Field(default_factory=list)
    schema_version: int = SCHEMA_VERSION
    permission_fingerprint: str | None = Field(default=None, max_length=64)

    @field_validator("metric_id")
    @classmethod
    def _metric_id_shape(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if not _METRIC_ID_RE.match(v):
            raise ValueError("metric_id must be a simple lowercase identifier")
        return v

    @field_validator("entity_ids")
    @classmethod
    def _entity_ids(cls, v: list[int]) -> list[int]:
        if len(v) > MAX_ENTITY_IDS:
            raise ValueError(f"at most {MAX_ENTITY_IDS} entity ids")
        if any(int(x) < 1 for x in v):
            raise ValueError("entity ids must be positive")
        return sorted({int(x) for x in v})

    @field_validator("period")
    @classmethod
    def _period(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip().lower()
        if v not in ALLOWED_PERIODS:
            raise ValueError("unsupported period")
        return v

    @field_validator("group_by")
    @classmethod
    def _group_by(cls, v: list[str]) -> list[str]:
        if len(v) > MAX_GROUP_BY:
            raise ValueError("too many group_by fields")
        bad = [x for x in v if x not in ALLOWED_GROUP_BY]
        if bad:
            raise ValueError("group_by field is not allowed")
        return list(v)

    @field_validator("aggregations")
    @classmethod
    def _aggs(cls, v: list[str]) -> list[str]:
        bad = [x for x in v if x not in ALLOWED_AGGREGATIONS]
        if bad:
            raise ValueError("aggregation is not allowed")
        return sorted(set(v))

    @field_validator("filters")
    @classmethod
    def _filters(cls, v: dict[str, Any]) -> dict[str, Any]:
        if len(v) > MAX_FILTERS:
            raise ValueError("too many filters")
        for key, val in v.items():
            if not re.match(r"^[a-z][a-z0-9_]{0,47}$", str(key)):
                raise ValueError("filter key must be a simple identifier")
            if not (val is None or isinstance(val, (str, int, float, bool))):
                raise ValueError("filter values must be simple scalars")
            if isinstance(val, str) and len(val) > 120:
                raise ValueError("filter value too long")
        return v


def bind_tenant(spec: AnalyticalQuerySpec, tenant_id: int, permission_fingerprint: str | None = None) -> AnalyticalQuerySpec:
    """Return a copy whose tenant (and optional permission fingerprint) are set by the server."""
    update: dict[str, Any] = {"tenant_id": int(tenant_id)}
    if permission_fingerprint is not None:
        update["permission_fingerprint"] = permission_fingerprint[:64]
    return spec.model_copy(update=update)


def permission_fingerprint_for(tenant_id: int, user_id: int, gate_results: dict[str, bool]) -> str:
    """Stable short hash of who is asking and what they may see (never reveals the permissions)."""
    payload = {"t": int(tenant_id), "u": int(user_id), "g": {k: bool(v) for k, v in sorted(gate_results.items())}}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:32]


def resolve_relative_dates(spec: AnalyticalQuerySpec, today: date) -> AnalyticalQuerySpec:
    """Turn ``period`` into absolute ``date_from`` / ``date_to``. Explicit dates always win."""
    if spec.period is None or (spec.date_from is not None and spec.date_to is not None):
        return spec
    p = spec.period
    start: date
    end: date
    if p == "today":
        start = end = today
    elif p == "yesterday":
        start = end = today - timedelta(days=1)
    elif p == "last_7_days":
        start, end = today - timedelta(days=6), today
    elif p == "last_30_days":
        start, end = today - timedelta(days=29), today
    elif p == "this_week":
        start = today - timedelta(days=today.weekday())
        end = today
    elif p == "this_month":
        start, end = today.replace(day=1), today
    elif p == "last_month":
        first_this = today.replace(day=1)
        end = first_this - timedelta(days=1)
        start = end.replace(day=1)
    elif p == "ytd":
        start, end = date(today.year, 1, 1), today
    else:  # pragma: no cover - validator blocks this
        return spec
    return spec.model_copy(
        update={"date_from": spec.date_from or start, "date_to": spec.date_to or end}
    )


def spec_cache_key(spec: AnalyticalQuerySpec) -> str:
    """Stable sha256 of the canonical spec. Pure data, no SQL. Needs a server-set tenant."""
    if spec.tenant_id is None:
        raise ValueError("spec.tenant_id must be set by the server before hashing")
    data = spec.model_dump(mode="json")
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
