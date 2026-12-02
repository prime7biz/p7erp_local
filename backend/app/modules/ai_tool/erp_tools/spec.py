"""ErpToolSpec — shared metadata for AI-callable ERP tools (see docs/ai-strategy/04 §3.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

SafetyClass = Literal["READ_ONLY", "DRAFT_ONLY", "COMMIT_REQUIRED"]
ToolSurface = Literal["agent", "keyword", "mcp"]


@dataclass(frozen=True)
class ErpToolSpec:
    name: str
    module: str
    permission_key: str
    safety_class: SafetyClass
    autonomy_max: int  # 1..5 ceiling; tenant policy may lower it
    requires_artifact: bool
    audit_resource: str
    sensitive: bool
    erp_service: str | None = None
    domain_permission_key: str | None = None
    idempotency_fields: tuple[str, ...] = ()
    description: str = ""
    # P2-1: which execution surfaces may expose this name (handlers stay separate).
    surfaces: frozenset[str] = field(default_factory=frozenset)
