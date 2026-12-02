"""P1-6 numeric consistency guard (pure, no I/O).

Every number that appears in a narrative must match a value in the facts snapshot the narrative was built from.
A number matches when it equals a fact after rounding the fact to the narrative's own decimal places, or when it
equals a fact expressed as a percentage (0.125 matches "12.5%"). Digits inside dates in the facts ("2026-12-01")
count as facts too, so a narrative may repeat the date.

Known limits (documented, not hidden):
- Number words ("three") are not checked.
- A number that happens to equal a fact at the same precision is accepted even if it refers to something else.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

# A number token: optional sign, digits with optional thousands commas, optional decimals, optional percent.
# The lookbehind/lookahead stop a number from being cut in half ("2026" is never read as "202").
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_.])-?\d+(?:,\d{3})*(?:\.\d+)?%?(?![0-9])")
_MAX_NARRATIVE_CHARS = 4000
_MAX_FACT_NUMBERS = 2000


@dataclass(frozen=True)
class GuardResult:
    passed: bool
    checked: int
    unmatched: list[str] = field(default_factory=list)


def _parse_token(token: str) -> tuple[Decimal, int, bool] | None:
    """(value, decimal places, is_percent) for a number token, or None when it cannot be parsed."""
    is_percent = token.endswith("%")
    raw = token.rstrip("%").replace(",", "")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    places = len(raw.split(".", 1)[1]) if "." in raw else 0
    return value, places, is_percent


def _collect_fact_numbers(node: Any, out: list[Decimal]) -> None:
    if len(out) >= _MAX_FACT_NUMBERS:
        return
    if isinstance(node, bool) or node is None:
        return
    if isinstance(node, (int, float, Decimal)):
        try:
            out.append(Decimal(str(node)))
        except InvalidOperation:
            pass
        return
    if isinstance(node, str):
        for token in _NUMBER_RE.findall(node):
            parsed = _parse_token(token)
            if parsed is not None:
                out.append(parsed[0])
        return
    if isinstance(node, dict):
        for value in node.values():
            _collect_fact_numbers(value, out)
        return
    if isinstance(node, (list, tuple)):
        for value in node:
            _collect_fact_numbers(value, out)


def _matches(value: Decimal, places: int, is_percent: bool, facts: list[Decimal]) -> bool:
    quantum = Decimal(1).scaleb(-places) if places > 0 else Decimal(1)
    for fact in facts:
        candidates = [fact * 100] if is_percent else [fact]
        if is_percent:
            candidates.append(fact)  # "12.5%" written for a fact already expressed as 12.5
        for candidate in candidates:
            if candidate.quantize(quantum, rounding=ROUND_HALF_UP) == value.quantize(quantum, rounding=ROUND_HALF_UP):
                return True
    return False


def check_numbers(narrative: str, facts: dict[str, Any]) -> GuardResult:
    """Pass only when every number in `narrative` matches a number in `facts`. Empty narrative fails."""
    text = narrative or ""
    if not text.strip():
        return GuardResult(passed=False, checked=0, unmatched=[])
    # Never truncate: a number past the limit would be shown without being checked, so overlong text fails.
    if len(text) > _MAX_NARRATIVE_CHARS:
        return GuardResult(passed=False, checked=0, unmatched=["<narrative too long>"])
    fact_numbers: list[Decimal] = []
    _collect_fact_numbers(facts, fact_numbers)
    checked = 0
    unmatched: list[str] = []
    for token in _NUMBER_RE.findall(text):
        parsed = _parse_token(token)
        if parsed is None:
            unmatched.append(token)
            checked += 1
            continue
        checked += 1
        value, places, is_percent = parsed
        if not _matches(value, places, is_percent, fact_numbers):
            unmatched.append(token)
    return GuardResult(passed=not unmatched, checked=checked, unmatched=unmatched)
