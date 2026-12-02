"""Customer Portal read-only Q&A over buyer-safe dashboard facts (Wave 1B).

Strict tenant flag ``customer_portal_ai_qa_v1`` (default OFF). Rules-first answers;
never invents money or exposes another buyer's data.
"""

from __future__ import annotations

import re
from typing import Any


_SAFE_KEYS = (
    "open_orders",
    "pending_approvals",
    "shipments_in_transit",
    "orders_awaiting_response",
)


def answer_customer_qa(question: str, facts: dict[str, Any]) -> dict[str, Any]:
    """Pure rules Q&A. ``facts`` must already be scoped to the signed-in buyer."""
    q = (question or "").strip().lower()
    findings: list[str] = []
    for key in _SAFE_KEYS:
        if key in facts and facts[key] is not None:
            label = key.replace("_", " ")
            findings.append(f"{label}: {facts[key]}")
    if not findings:
        findings.append("No buyer-safe counts are available on the dashboard right now.")

    if re.search(r"order|shipment|approval|pending", q):
        summary = "Here are your current order / shipment / approval counts from the portal dashboard."
    else:
        summary = "Buyer-safe portal snapshot (counts only — no prices or other buyers)."

    return {
        "summary": summary,
        "findings": findings[:8],
        "facts_used": {k: facts[k] for k in _SAFE_KEYS if k in facts},
        "source": "rules",
        "question": (question or "")[:300],
    }
