"""Wave 3 executor stub: COMMIT_REQUIRED tools may only return simulations.

Full permission / artifact / idempotency pipeline lands with unified approvals (P2-2).
Until then this module exists so callers have one place to ask "may this commit?" and
the answer for every registered commit tool is "no — simulation only".
"""

from __future__ import annotations

from typing import Any

from app.modules.ai_tool.erp_tools.registry import get_spec


class ErpToolCommitBlocked(RuntimeError):
    """Raised when code tries to treat an L4 MCP tool as a real ERP write."""


def assert_simulation_only(tool_name: str, *, feature_flags: object | None = None) -> None:
    """Block real COMMIT execution unless an L4 adapter flag unlocks that tool."""
    from app.common.tenant_feature_keys import is_ai_l4_draft_inquiry_v1_enabled

    spec = get_spec(tool_name)
    if spec is None:
        return
    if spec.safety_class != "COMMIT_REQUIRED":
        return
    if tool_name == "create_sales_inquiry" and is_ai_l4_draft_inquiry_v1_enabled(feature_flags):
        return
    raise ErpToolCommitBlocked(
        f"Tool {tool_name!r} is COMMIT_REQUIRED and still simulation-only "
        "(enable ai_l4_draft_inquiry_v1 for draft inquiry only; voucher/GRN stay simulated)."
    )


def describe_execution_mode(tool_name: str, *, feature_flags: object | None = None) -> dict[str, Any]:
    from app.common.tenant_feature_keys import is_ai_l4_draft_inquiry_v1_enabled

    spec = get_spec(tool_name)
    if spec is None:
        return {"known": False, "execution_mode": "unknown"}
    if spec.safety_class == "COMMIT_REQUIRED":
        l4_inquiry = tool_name == "create_sales_inquiry" and is_ai_l4_draft_inquiry_v1_enabled(
            feature_flags
        )
        return {
            "known": True,
            "name": spec.name,
            "safety_class": spec.safety_class,
            "execution_mode": "l4_draft" if l4_inquiry else "simulation",
            "committed": bool(l4_inquiry),
            "requires_artifact": spec.requires_artifact,
            "sensitive": spec.sensitive,
        }
    return {
        "known": True,
        "name": spec.name,
        "safety_class": spec.safety_class,
        "execution_mode": "live_read_or_draft",
        "requires_artifact": spec.requires_artifact,
    }
