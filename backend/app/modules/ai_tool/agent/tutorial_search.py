"""Search the slim in-app tutorial catalog (product Help), not tenant knowledge docs.

The catalog JSON is generated from frontend tutorial sections
(`frontend/scripts/generate-tutorial-catalog-for-ai.ts`) into
``backend/app/modules/ai_tool/data/tutorial_catalog.generated.json``.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "tutorial_catalog.generated.json"
_MAX_HITS = 6
_TOKEN = re.compile(r"[a-z0-9]{2,}", re.I)

# Common user spellings → phrases that appear in tutorial titles/summaries/keywords.
_SYNONYMS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bgate\s*pass(es)?\b", re.I), "gate pass"),
    (re.compile(r"\bgatepass(es)?\b", re.I), "gate pass"),
    (re.compile(r"\bgrn\b", re.I), "goods receiving grn"),
    (re.compile(r"\bchallan\b", re.I), "delivery challan"),
    (re.compile(r"\b(accounts?|accounting)\s+(entry|entries|voucher)\b", re.I), "voucher entry"),
    (re.compile(r"\b(voucher|journal)\s+(entry|entries)\b", re.I), "voucher entry"),
    (re.compile(r"\b(entry|entries)\s+(dibo|korbo|korte)\b", re.I), "voucher entry"),
    (re.compile(r"\b(ami\s+)?kivabe\b", re.I), "how to"),
    (re.compile(r"\bki\s*vabe\b", re.I), "how to"),
    (re.compile(r"\bhow\s+do\s+i\b", re.I), "how to"),
    (re.compile(r"\bbtb\b", re.I), "btb lc"),
    (re.compile(r"\bpi\b", re.I), "proforma invoice"),
    (re.compile(r"\bmsc\b", re.I), "master contract export lc"),
)

_HOWTO = re.compile(
    r"(how\s+do\s+i|how\s+to|how\s+can\s+i|tutorial|help\s+me|"
    r"kivabe|ki\s*vabe|kibhabe|create\s+a|make\s+a|enter\s+a)",
    re.I,
)


@lru_cache(maxsize=1)
def _load_catalog() -> list[dict[str, Any]]:
    if not _CATALOG_PATH.is_file():
        return []
    try:
        raw = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []
    return [e for e in raw if isinstance(e, dict) and e.get("id") and e.get("title")]


def reload_catalog() -> None:
    """Clear cache (tests / after regenerating the file)."""
    _load_catalog.cache_clear()


def looks_like_howto(query: str) -> bool:
    return bool(_HOWTO.search(query or ""))


def expand_query(query: str) -> str:
    """Normalise common spellings so 'gatepass' matches 'gate pass' tutorials."""
    q = (query or "").strip().lower()
    extras: list[str] = []
    for pattern, replacement in _SYNONYMS:
        if pattern.search(q):
            extras.append(replacement)
            q = pattern.sub(replacement, q)
    # Split glued compounds: gatepass → already handled; also try inserting space before Pass/Pass-like
    if "gatepass" in (query or "").lower().replace(" ", ""):
        extras.append("gate pass")
    if extras:
        q = f"{q} {' '.join(extras)}"
    return q


def search_tutorials(query: str, *, limit: int = _MAX_HITS) -> dict[str, Any]:
    raw_q = (query or "").strip()
    if len(raw_q) < 2:
        return {"summary": "Give at least 2 characters to search for.", "data": {"items": []}, "citations": []}
    expanded = expand_query(raw_q)
    tokens = set(_TOKEN.findall(expanded))
    # Prefer domain tokens over filler
    filler = {"how", "do", "to", "the", "a", "an", "for", "and", "or", "my", "me", "can", "i", "ami", "er", "of"}
    domain_tokens = {t for t in tokens if t not in filler}
    scored: list[tuple[int, dict[str, Any]]] = []
    for entry in _load_catalog():
        title = str(entry.get("title") or "")
        summary = str(entry.get("summary") or "")
        keywords = " ".join(str(k) for k in (entry.get("keywords") or []) if k)
        routes = " ".join(str(r) for r in (entry.get("routes") or []) if r)
        tid = str(entry.get("id") or "")
        hay = f"{title} {summary} {keywords} {routes} {tid.replace('-', ' ')}".lower()
        score = 0
        for phrase in ("gate pass", "voucher entry", "goods receiving", "delivery challan"):
            if phrase in expanded and phrase in hay:
                score += 20
        if expanded in hay:
            score += 10
        for tok in domain_tokens or tokens:
            if tok in hay:
                score += 3
            if tok in title.lower():
                score += 5
            if tok in tid.replace("-", " "):
                score += 4
        if score <= 0:
            continue
        scored.append((score, entry))
    scored.sort(key=lambda x: (-x[0], str(x[1].get("title") or "")))
    hits = []
    citations = []
    for _, entry in scored[: max(1, min(limit, _MAX_HITS))]:
        tid = str(entry["id"])
        href = f"/app/tutorials/{tid}"
        item = {
            "id": tid,
            "title": entry.get("title"),
            "summary": entry.get("summary"),
            "routes": entry.get("routes") or [],
            "href": href,
        }
        hits.append(item)
        citations.append({"label": str(entry.get("title")), "href": href, "record_type": "tutorial"})
    return {
        "summary": f"Found {len(hits)} tutorial(s).",
        "data": {"items": hits, "query_expanded": expanded},
        "citations": citations,
    }
