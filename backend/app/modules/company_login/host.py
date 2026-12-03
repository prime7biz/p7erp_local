"""Host helpers for company login URLs (kill-switch aware)."""

from __future__ import annotations

from app.config import get_settings

# Host labels that are never treated as a company slug (apex-like).
_EXCLUDED_HOST_LABELS = frozenset({"www", "platform"})


def company_login_urls_enabled() -> bool:
    return bool(get_settings().company_login_urls_enabled)


def company_login_base_domain() -> str:
    return (get_settings().company_login_base_domain or "prime7erp.com").strip().lower().lstrip(".")


def build_company_host(slug: str) -> str:
    """Canonical company host: ``{slug}.{base}`` (no scheme)."""
    clean = (slug or "").strip().lower()
    return f"{clean}.{company_login_base_domain()}"


def extract_slug_from_host(host: str | None) -> str | None:
    """Return company slug when kill-switch is ON and Host is ``{slug}.{base}``.

    Excludes apex, ``www``, and ``platform``. Returns None when the feature is off
    or the host is not a single-level company subdomain.
    """
    if not company_login_urls_enabled():
        return None
    raw = (host or "").strip().lower()
    if not raw:
        return None
    # Drop port (localhost:8000, example.com:443)
    if ":" in raw and not raw.endswith("]"):
        raw = raw.rsplit(":", 1)[0]
    base = company_login_base_domain()
    if raw == base or raw == f"www.{base}" or raw == f"platform.{base}":
        return None
    suffix = f".{base}"
    if not raw.endswith(suffix):
        return None
    label = raw[: -len(suffix)]
    if not label or "." in label:
        # Multi-level (a.b.base) or empty — not supported.
        return None
    if label in _EXCLUDED_HOST_LABELS:
        return None
    return label
