"""Enterprise AI Phase 6: offline readiness.

Two layers already exist and need no internet / paid model:
1. Zero-LLM: Instant Answer Box + Metric Registry (``semantic/instant_box.py``) answer known KPIs deterministically.
2. Ollama fallback: ``llm_provider/ollama_provider.py`` is the local Tier-1 model used when OpenRouter is not
   configured or ``OPENROUTER_TIER1_PREFERRED=false`` (settings ``ollama_enabled`` / ``ollama_url`` / ``ollama_model``).

``offline_ai_ready()`` only reports configuration (no network call).
"""

from __future__ import annotations

from typing import Any

from app.config import get_settings


def offline_ai_ready() -> dict[str, Any]:
    s = get_settings()
    ollama_on = bool(getattr(s, "ollama_enabled", False)) and bool((getattr(s, "ollama_url", "") or "").strip())
    model = (getattr(s, "ollama_model", "") or "").strip()
    return {
        "zero_llm_ready": True,  # Metric Registry + Instant Answer need only the database
        "ollama_configured": ollama_on and bool(model),
        "ollama_model": model if ollama_on else None,
        "ready": True,  # zero-LLM path always works; Ollama adds free-text answers offline
        "note": "Zero-LLM KPIs always work offline. Free-text answers offline need the Ollama service running.",
    }
