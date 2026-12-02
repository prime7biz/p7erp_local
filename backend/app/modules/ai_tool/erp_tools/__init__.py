"""Unified ERP tool specs (Wave 3 / P2-1).

When tenant flag ``ai_unified_tool_registry_v1`` is ON, MCP COMMIT_REQUIRED safety
and overlapping chat/agent permission keys read this package via
``resolve_tool_auth`` / ``shared_spec_overlay``. Handler dispatch stays on three
surfaces (agent / keyword / mcp); ``ErpToolSpec.surfaces`` tags membership.
L4 adapters cannot be enabled without going through one safety definition here.
"""

from app.modules.ai_tool.erp_tools.registry import (
    ERP_TOOL_SPECS,
    get_spec,
    list_specs,
    names_for_surface,
    resolve_tool_auth,
    shared_spec_overlay,
)
from app.modules.ai_tool.erp_tools.spec import ErpToolSpec, SafetyClass, ToolSurface

__all__ = [
    "ERP_TOOL_SPECS",
    "ErpToolSpec",
    "SafetyClass",
    "ToolSurface",
    "get_spec",
    "list_specs",
    "names_for_surface",
    "resolve_tool_auth",
    "shared_spec_overlay",
]
