"""Derive timezone / currency defaults from ISO country codes."""

from __future__ import annotations

from typing import Any

# Minimal table — unknown countries fall back to UTC / USD.
_COUNTRY_DEFAULTS: dict[str, dict[str, Any]] = {
    "BD": {"timezone": "Asia/Dhaka", "base_currency": "BDT", "weekend_days": ["FRI", "SAT"]},
    "IN": {"timezone": "Asia/Kolkata", "base_currency": "INR", "weekend_days": ["SAT", "SUN"]},
    "PK": {"timezone": "Asia/Karachi", "base_currency": "PKR", "weekend_days": ["SAT", "SUN"]},
    "LK": {"timezone": "Asia/Colombo", "base_currency": "LKR", "weekend_days": ["SAT", "SUN"]},
    "NP": {"timezone": "Asia/Kathmandu", "base_currency": "NPR", "weekend_days": ["SAT", "SUN"]},
    "AE": {"timezone": "Asia/Dubai", "base_currency": "AED", "weekend_days": ["SAT", "SUN"]},
    "SA": {"timezone": "Asia/Riyadh", "base_currency": "SAR", "weekend_days": ["FRI", "SAT"]},
    "GB": {"timezone": "Europe/London", "base_currency": "GBP", "weekend_days": ["SAT", "SUN"]},
    "US": {"timezone": "America/New_York", "base_currency": "USD", "weekend_days": ["SAT", "SUN"]},
    "EU": {"timezone": "Europe/Berlin", "base_currency": "EUR", "weekend_days": ["SAT", "SUN"]},
    "DE": {"timezone": "Europe/Berlin", "base_currency": "EUR", "weekend_days": ["SAT", "SUN"]},
    "FR": {"timezone": "Europe/Paris", "base_currency": "EUR", "weekend_days": ["SAT", "SUN"]},
    "NL": {"timezone": "Europe/Amsterdam", "base_currency": "EUR", "weekend_days": ["SAT", "SUN"]},
    "TR": {"timezone": "Europe/Istanbul", "base_currency": "TRY", "weekend_days": ["SAT", "SUN"]},
    "CN": {"timezone": "Asia/Shanghai", "base_currency": "CNY", "weekend_days": ["SAT", "SUN"]},
    "HK": {"timezone": "Asia/Hong_Kong", "base_currency": "HKD", "weekend_days": ["SAT", "SUN"]},
    "SG": {"timezone": "Asia/Singapore", "base_currency": "SGD", "weekend_days": ["SAT", "SUN"]},
}


def locale_defaults_for_country(country_code: str | None) -> dict[str, Any]:
    code = (country_code or "BD").strip().upper() or "BD"
    base = _COUNTRY_DEFAULTS.get(code)
    if base:
        return {"country_code": code, **dict(base)}
    return {
        "country_code": code,
        "timezone": "UTC",
        "base_currency": "USD",
        "weekend_days": ["SAT", "SUN"],
    }
