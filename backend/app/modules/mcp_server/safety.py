from __future__ import annotations

import hmac
import logging
from typing import Any, Literal

from app.common.tenant_feature_keys import is_ai_unified_tool_registry_v1_enabled
from app.config import get_settings

logger = logging.getLogger(__name__)

SafetyClass = Literal["READ_ONLY", "DRAFT_ONLY", "COMMIT_REQUIRED"]

# Higher number = stricter (SEC-P2-1-01: never demote COMMIT when maps disagree).
_SAFETY_RANK: dict[str, int] = {"READ_ONLY": 0, "DRAFT_ONLY": 1, "COMMIT_REQUIRED": 2}

# Tool name -> safety class (MCP-registered tools). When ai_unified_tool_registry_v1 is ON,
# COMMIT_REQUIRED entries must also exist in ERP_TOOL_SPECS (see get_tool_safety_class).
TOOL_SAFETY: dict[str, SafetyClass] = {
    "create_sales_inquiry": "COMMIT_REQUIRED",
    "create_financial_voucher": "COMMIT_REQUIRED",
    "process_goods_receipt": "COMMIT_REQUIRED",
    "search_unstructured_context": "READ_ONLY",
    "analyze_structured_metrics": "READ_ONLY",
    "generate_forecast": "DRAFT_ONLY",
    # create_system_task: dynamic (approval_gated -> COMMIT_REQUIRED) via effective_tool_safety
    "create_system_task": "DRAFT_ONLY",
}


def _stricter_safety(a: SafetyClass, b: SafetyClass) -> SafetyClass:
    return a if _SAFETY_RANK.get(a, 0) >= _SAFETY_RANK.get(b, 0) else b


def get_tool_safety_class(tool_name: str, *, feature_flags: Any = None) -> SafetyClass:
    """Resolve static safety class.

    When unified registry is ON and a spec exists, take the *stricter* of TOOL_SAFETY and
    ErpToolSpec so a demoted registry entry cannot skip human approval (SEC-P2-1-01).
    """
    legacy = TOOL_SAFETY.get(tool_name, "READ_ONLY")
    if is_ai_unified_tool_registry_v1_enabled(feature_flags):
        from app.modules.ai_tool.erp_tools.registry import get_spec

        spec = get_spec(tool_name)
        if spec is not None:
            return _stricter_safety(legacy, spec.safety_class)  # type: ignore[arg-type]
    return legacy


def is_read_only_tool(tool_name: str, *, feature_flags: Any = None) -> bool:
    """True only for tools explicitly classified READ_ONLY (unknown names are not read-only)."""
    return get_tool_safety_class(tool_name, feature_flags=feature_flags) == "READ_ONLY"


def effective_tool_safety(
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    *,
    feature_flags: Any = None,
) -> SafetyClass:
    """Resolve safety class; create_system_task depends on classified task_category."""
    args = arguments or {}
    if tool_name == "create_system_task":
        from app.modules.ai_tool.tasks.policies import classify_task

        cat, _ = classify_task(str(args.get("task_type") or ""))
        if cat == "approval_gated":
            return "COMMIT_REQUIRED"
        return "DRAFT_ONLY"
    return get_tool_safety_class(tool_name, feature_flags=feature_flags)


def check_commit_allowed(
    *,
    tool_name: str,
    arguments: dict[str, Any],
    feature_flags: Any = None,
) -> tuple[bool, str | None]:
    """
    COMMIT_REQUIRED tools must not execute without explicit human approval payload.

    When settings.mcp_commit_bypass is True (e.g. local dev), execution is allowed
    without approval for backward compatibility with demos.

    When ``ai_unified_tool_registry_v1`` is ON, static COMMIT_REQUIRED MCP tools must
    also appear in ``ERP_TOOL_SPECS`` (P2-1).
    """
    if is_ai_unified_tool_registry_v1_enabled(feature_flags):
        from app.modules.ai_tool.erp_tools.registry import get_spec

        # Static commit tools listed in TOOL_SAFETY must be registered in ErpToolSpec.
        if TOOL_SAFETY.get(tool_name) == "COMMIT_REQUIRED" and get_spec(tool_name) is None:
            return (
                False,
                "Tool is not registered in the unified ErpToolSpec registry "
                "(ai_unified_tool_registry_v1).",
            )

    safety = effective_tool_safety(tool_name, arguments, feature_flags=feature_flags)
    if safety != "COMMIT_REQUIRED":
        return True, None

    settings = get_settings()
    if getattr(settings, "mcp_commit_bypass", False):
        logger.warning("MCP COMMIT_REQUIRED tool %s executed with mcp_commit_bypass=True", tool_name)
        return True, None

    if bool(arguments.get("human_approval_confirmed")) is True:
        token = str(arguments.get("human_approval_token") or "").strip()
        expected = (getattr(settings, "mcp_human_approval_secret", "") or "").strip()
        if expected and token and hmac.compare_digest(token.encode(), expected.encode()):
            return True, None
        if not expected:
            return (
                False,
                "MCP_HUMAN_APPROVAL_SECRET is not configured. COMMIT_REQUIRED tools are blocked.",
            )
        return False, "Invalid or missing human_approval_token for COMMIT_REQUIRED tool."

    return (
        False,
        "This action requires human approval. Set human_approval_confirmed=true and a valid "
        "human_approval_token after user approval, or enable mcp_commit_bypass for local demos.",
    )


def artifact_commit_tool_names(*, feature_flags: Any = None) -> frozenset[str]:
    """Names that use the approval-artifact commit path."""
    if is_ai_unified_tool_registry_v1_enabled(feature_flags):
        from app.modules.ai_tool.erp_tools.registry import commit_required_names

        return commit_required_names()
    return frozenset(
        {"create_sales_inquiry", "create_financial_voucher", "process_goods_receipt"}
    )
