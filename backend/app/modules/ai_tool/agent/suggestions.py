"""L3 suggestion chips for chat (no write tools in AGENT_TOOLS).

When ``ai_chat_suggestions_v1`` is on, the assistant may attach open-screen / draft-hint
chips in ``content_json.suggestions``. Confirming a draft runs through existing Automation
UI/API — never through the agent tool loop.
"""

from __future__ import annotations

from typing import Any

from app.common.tenant_feature_keys import is_ai_chat_suggestions_v1_enabled
from app.models import Tenant
from app.modules.ai_tool.agent.loop import AgentOutcome


def build_agent_suggestions(
    *,
    tenant: Tenant,
    outcome: AgentOutcome,
    prompt: str,
) -> list[dict[str, Any]]:
    """Heuristic, read-only suggestion chips from citations and the user question."""
    flags = tenant.feature_flags if isinstance(tenant.feature_flags, dict) else {}
    if not is_ai_chat_suggestions_v1_enabled(flags):
        return []

    suggestions: list[dict[str, Any]] = []
    seen_href: set[str] = set()
    for c in outcome.citations[:4]:
        href = str(c.get("href") or "")
        label = str(c.get("label") or "Open record")
        if not href.startswith("/app/") or href in seen_href:
            continue
        seen_href.add(href)
        suggestions.append({"kind": "open", "label": f"Open {label}", "href": href})

    lower = (prompt or "").lower()
    how_to = any(w in lower for w in ("how do i", "how to", "tutorial", "help me", "kivabe", "ki vabe"))
    if how_to and "/app/tutorials" not in seen_href:
        suggestions.append(
            {
                "kind": "open",
                "label": "Browse Help & Tutorials",
                "href": "/app/tutorials",
            }
        )

    # Draft hints only — user must confirm on Automation; agent never writes.
    if any(w in lower for w in ("remind", "follow up", "follow-up", "note for")):
        suggestions.append(
            {
                "kind": "draft_hint",
                "label": "Propose a draft follow-up",
                "draft_action": "followup",
                "note": "Open AI → Automation to propose and confirm a draft. The chat cannot create it by itself.",
                "href": "/app/ai/automation",
            }
        )

    return suggestions[:5]
