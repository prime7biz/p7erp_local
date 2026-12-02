"""P0-5 token-cost estimates for AI usage logs (pure functions, no database access).

Prices come from the optional ``AI_MODEL_PRICES_JSON`` setting, USD per 1M tokens, split into input and output.
A model with no configured price keeps the legacy flat estimate, so budget enforcement does not change for
models that are not priced yet. Bad configuration is logged and ignored; it never blocks a request.

These are estimates for budgets and reports, not invoices. Keep the price table in step with the provider's
published prices.
"""

from __future__ import annotations

import json
import logging
from decimal import Decimal, InvalidOperation

logger = logging.getLogger(__name__)

# Legacy flat estimate (USD per 1M tokens) for models without a configured price.
DEFAULT_COST_PER_1M_TOKENS = Decimal("0.075")
SOURCE_CONFIGURED = "configured"
SOURCE_DEFAULT = "default"
_MILLION = Decimal(1_000_000)
_USD_QUANT = Decimal("0.000001")
# Bounds so a bad price or token count cannot overflow AiUsageLog.estimated_cost_usd (Numeric(10, 6)).
MAX_PRICE_PER_1M = Decimal("100000")
MAX_COST_USD = Decimal("9999.999999")
MAX_TOKENS = 2_000_000_000  # fits a 32-bit integer column

PriceTable = dict[str, tuple[Decimal, Decimal]]


def parse_price_table(raw: str | None) -> PriceTable:
    """Return {model: (input_per_1m, output_per_1m)}. Invalid entries are skipped; invalid JSON gives {}."""
    if not raw or not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("ai_model_prices_json is not valid JSON; using the default estimate for every model")
        return {}
    if not isinstance(data, dict):
        logger.warning("ai_model_prices_json must be a JSON object; using the default estimate")
        return {}
    table: PriceTable = {}
    for model, spec in data.items():
        if not isinstance(model, str) or not model.strip() or not isinstance(spec, dict):
            continue
        try:
            inp = Decimal(str(spec["input_per_1m"]))
            out = Decimal(str(spec["output_per_1m"]))
        except (KeyError, InvalidOperation, ValueError, TypeError, RecursionError):
            continue
        if not (inp.is_finite() and out.is_finite()) or inp < 0 or out < 0:
            continue
        if inp > MAX_PRICE_PER_1M or out > MAX_PRICE_PER_1M:
            continue
        table[model.strip()] = (inp, out)
    return table


def estimate_cost_usd(
    model: str | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    total_tokens: int | None,
    *,
    price_table: PriceTable,
) -> tuple[Decimal, str]:
    """Return (cost in USD rounded to 6 places, source). Source is "configured" or "default"."""
    pt = clamp_tokens(prompt_tokens)
    ct = clamp_tokens(completion_tokens)
    tt = clamp_tokens(total_tokens) if total_tokens is not None else pt + ct
    price = price_table.get((model or "").strip()) if model else None
    if price is not None and (pt or ct):
        inp, out = price
        cost = (Decimal(pt) * inp + Decimal(ct) * out) / _MILLION
        return _bounded_cost(cost), SOURCE_CONFIGURED
    cost = Decimal(tt) / _MILLION * DEFAULT_COST_PER_1M_TOKENS
    return _bounded_cost(cost), SOURCE_DEFAULT


def clamp_tokens(value: int | None) -> int:
    """Non-negative, 32-bit-safe token count (provider values are not trusted)."""
    try:
        n = int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0
    return min(max(0, n), MAX_TOKENS)


def _bounded_cost(cost: Decimal) -> Decimal:
    if not cost.is_finite() or cost < 0:
        return Decimal("0.000000")
    return min(cost.quantize(_USD_QUANT), MAX_COST_USD)
