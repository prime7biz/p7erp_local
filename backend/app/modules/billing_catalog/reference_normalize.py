"""Canonical bank-reference sanitizer for global uniqueness."""

from __future__ import annotations

import re
import unicodedata

# Zero-width / format characters that must not create distinct keys.
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
# Any Unicode whitespace (including NBSP) collapses away.
_WS_RE = re.compile(r"\s+", re.UNICODE)


def normalize_payment_reference(value: str | None) -> str | None:
    """Strip all Unicode whitespace + zero-width/format chars and lowercase.

    Returns None for empty / whitespace-only input.
    """
    if value is None:
        return None
    text = unicodedata.normalize("NFKC", str(value))
    text = _ZERO_WIDTH_RE.sub("", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    text = _WS_RE.sub("", text)
    text = text.strip().lower()
    return text or None
