"""P1-10 structural defences for tool results sent to the model (pure, no I/O).

Tool results are untrusted: they carry user-typed text (names, notes, descriptions) and may carry HR, payroll or
bank fields. Before a result is serialised for the model (flag ``ai_untrusted_tool_data_v1``) this module:

1. masks any field whose key names a bank account, identity, credential or pay value, at any depth. This is fail
   closed: it applies whatever the caller's permissions. A sensitive block keeps only its ``allowed`` flag, if it
   has one. Keys match on whole words (``unidentified`` is not ``nid``). A bare ``bank`` key is masked only when its
   value is not a plain number, so bank balances stay visible;
2. removes chat-template control tokens (``<|im_start|>``, ``</s>``, ``[INST]``, ``<start_of_turn>``...) and turns
   role labels at the start of a line (``system:``, ``assistant:``...) into plain text, so stored text cannot pose
   as a system or assistant message. Text is NFKC-normalised first and zero-width characters are removed;
3. caps string length, list length, key count and nesting depth. Unknown Python objects are never stringified
   (that could print sensitive fields); they go through ``model_dump`` or become a placeholder.

It adds to the existing defences and does not replace them: the prompt screen (``guardrails.screen_prompt``), the
PII redaction (``llm_provider/prompt_sanitizer.py``) and the system prompt rule that tool data is not instructions.
Tool results stay JSON, so quotes inside values cannot close the structure.

Known limits: key-name masking can miss a sensitive value stored under a neutral key, and a label/value row such as
``{"label": "Salary", "value": ...}`` is not detected. It is a second layer behind the per-tool field allowlists,
not a replacement for them. Text neutralising is best-effort against prompt injection, not a guarantee.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

MAX_STRING_CHARS = 600
MAX_LIST_ITEMS = 200
MAX_DICT_KEYS = 200
MAX_DEPTH = 8
MASKED = "[masked]"

# Whole-word tokens: a key is sensitive when one of its word tokens (split on _ - space . or camelCase
# boundaries) is in this set. "nid" matches "employee_nid" but not "unidentified".
SENSITIVE_KEY_TOKENS: frozenset[str] = frozenset(
    {
        "nid",
        "passport",
        "password",
        "secret",
        "token",
        "apikey",
        "salary",
        "salaries",
        "wage",
        "wages",
        "bonus",
        "bonuses",
        "payslip",
        "payslips",
        "dob",
        "iban",
        "swift",
        "routing",
        "provident",
    }
)

# Short words that are sensitive only as the whole key ("gross" yes, "gross_margin" no).
SENSITIVE_EXACT_KEYS: frozenset[str] = frozenset({"gross", "basic", "pin", "tin"})

# Multi-word phrases matched against the lower-cased key with word boundaries.
SENSITIVE_KEY_PHRASES: tuple[str, ...] = (
    "account_number",
    "account_no",
    "bank_account",
    "bank_details",
    "bank_iban",
    "date_of_birth",
    "birth_date",
    "net_pay",
    "gross_pay",
    "basic_pay",
    "basic_salary",
    "provident_fund",
    "tax_id",
    "api_key",
)

# An exact key "bank" is masked only when its value is not a plain number (bank balances stay visible).
_BANK_KEY = "bank"

_CONTROL_TOKENS = re.compile(
    r"<\|[^<>|]{0,40}\|>|</?s>|\[/?INST\]|<</?SYS>>|</?start_of_turn>|</?end_of_turn>", re.IGNORECASE
)
_ROLE_LINE = re.compile(r"(?im)^([ \t#*>_\-]*)(system|assistant|developer|tool|user)[ \t*_]*:")
_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")
_LINE_BREAKS = re.compile("\r\n|\r|\u2028|\u2029|\x85")
_TOKEN_SPLIT = re.compile(r"[^a-z0-9]+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _key_tokens(key: str) -> list[str]:
    spaced = _CAMEL.sub("_", key)
    return [t for t in _TOKEN_SPLIT.split(spaced.lower()) if t]


def is_sensitive_key(key: str) -> bool:
    tokens = _key_tokens(key)
    if "_".join(tokens) in SENSITIVE_EXACT_KEYS:
        return True
    if any(t in SENSITIVE_KEY_TOKENS for t in tokens):
        return True
    padded = "_" + "_".join(tokens) + "_"
    return any(f"_{phrase}_" in padded for phrase in SENSITIVE_KEY_PHRASES)


def _is_sensitive_entry(key: str, value: Any) -> bool:
    if key.strip().lower() == _BANK_KEY:
        return _is_masked_bank_value(value)
    return is_sensitive_key(key)


def neutralise_text(text: str) -> str:
    """Normalise, remove model control tokens, de-label role lines and cap the length."""
    t = unicodedata.normalize("NFKC", text)
    t = _ZERO_WIDTH.sub("", t)
    t = _LINE_BREAKS.sub("\n", t)
    # Put a marker on its own line so a role label that followed the token is still at line start.
    t = _CONTROL_TOKENS.sub("\n[removed]\n", t)
    t = _ROLE_LINE.sub(lambda m: f"{m.group(1)}[{m.group(2)} label removed]:", t)
    if len(t) > MAX_STRING_CHARS:
        t = t[: MAX_STRING_CHARS - 1] + "…"
    return t


def _masked_value(value: Any) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {"masked": True}
        if isinstance(value.get("allowed"), bool):
            out["allowed"] = value["allowed"]
        return out
    return MASKED


def _is_masked_bank_value(value: Any) -> bool:
    if isinstance(value, dict):
        return True
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return False
    return isinstance(value, str) and not re.fullmatch(r"\s*-?[\d,]+(\.\d+)?\s*", value)


def prepare_tool_data(value: Any, *, depth: int = 0) -> Any:
    """Return a copy of ``value`` that is safe to show to the model."""
    if depth > MAX_DEPTH:
        return "[truncated: too deep]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, str):
        return neutralise_text(value)
    if isinstance(value, (date, datetime, UUID)):
        return neutralise_text(str(value))
    if isinstance(value, Enum):
        return neutralise_text(str(value.value))
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        items = list(value.items())
        for k, v in items[:MAX_DICT_KEYS]:
            raw_key = str(k)
            key = neutralise_text(raw_key)[:120]
            if _is_sensitive_entry(raw_key, v):
                out[key] = _masked_value(v)
            else:
                out[key] = prepare_tool_data(v, depth=depth + 1)
        if len(items) > MAX_DICT_KEYS:
            out["[more keys]"] = f"[{len(items) - MAX_DICT_KEYS} more keys not shown]"
        return out
    if isinstance(value, (list, tuple)):
        items_list = [prepare_tool_data(v, depth=depth + 1) for v in list(value)[:MAX_LIST_ITEMS]]
        if len(value) > MAX_LIST_ITEMS:
            items_list.append(f"[{len(value) - MAX_LIST_ITEMS} more items not shown]")
        return items_list
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            return prepare_tool_data(dump(mode="json"), depth=depth + 1)
        except Exception:  # noqa: BLE001 - fail closed on odd objects
            return "[unsupported value]"
    return "[unsupported value]"
