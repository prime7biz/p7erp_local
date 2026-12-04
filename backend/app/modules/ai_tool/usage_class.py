"""Enterprise AI R1-6: tiny helpers to classify AI usage as billable or non-billable.

No database column is needed: a failed / aborted run is written with ``estimated_cost_usd = 0`` and a
``non_billable:`` prefix on ``ai_usage_log.feature`` (the column is 64 characters wide).
"""

from __future__ import annotations

NON_BILLABLE_PREFIX = "non_billable:"
BILLABLE = "billable"
NON_BILLABLE = "non_billable"
_MAX_FEATURE_LEN = 64


def classify_ai_usage(feature: str | None, *, failed: bool) -> str:
    """Return ``"non_billable"`` for failed runs or already-prefixed features, else ``"billable"``."""
    if failed or (feature or "").startswith(NON_BILLABLE_PREFIX):
        return NON_BILLABLE
    return BILLABLE


def usage_feature_label(feature: str, *, failed: bool) -> str:
    """Feature text to store; adds the ``non_billable:`` prefix once for failed runs (fits 64 chars)."""
    if classify_ai_usage(feature, failed=failed) == BILLABLE:
        return feature[:_MAX_FEATURE_LEN]
    if feature.startswith(NON_BILLABLE_PREFIX):
        return feature[:_MAX_FEATURE_LEN]
    return (NON_BILLABLE_PREFIX + feature)[:_MAX_FEATURE_LEN]
