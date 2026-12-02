"""Trusted visitor-country resolution for public pricing.

Production accepts ``X-P7-Client-Country`` only when the immediate peer
(``request.client.host``) is inside ``TRUSTED_GEO_PROXY_CIDRS``.
Empty CIDR list = fail-closed (header ignored).
"""

from __future__ import annotations

import ipaddress
import logging
import re

from starlette.requests import Request

from app.common.client_ip import client_ip_from_request
from app.common.geoip_lookup import lookup_country_iso
from app.config import get_settings

logger = logging.getLogger(__name__)

_ISO2_RE = re.compile(r"^[A-Za-z]{2}$")
_HEADER = "x-p7-client-country"


def _parse_cidrs(raw: str) -> list[ipaddress._BaseNetwork]:
    networks: list[ipaddress._BaseNetwork] = []
    for part in (raw or "").split(","):
        token = part.strip()
        if not token:
            continue
        try:
            networks.append(ipaddress.ip_network(token, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid TRUSTED_GEO_PROXY_CIDRS entry: %s", token)
    return networks


def _peer_is_trusted(request: Request, networks: list[ipaddress._BaseNetwork]) -> bool:
    if not networks:
        return False
    peer = request.client.host if request.client and request.client.host else ""
    if not peer:
        return False
    try:
        addr = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return any(addr in net for net in networks)


def _normalize_iso(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip().upper()
    if text in {"XX", "T1", "A1", "A2"}:
        return None
    if not _ISO2_RE.match(text):
        return None
    return text


def resolve_visitor_country(request: Request, *, allow_query_override: bool | None = None) -> str:
    """Return ISO-3166-1 alpha-2 country for public pricing display."""
    settings = get_settings()
    default = (settings.public_pricing_default_country or "BD").strip().upper() or "BD"
    networks = _parse_cidrs(settings.trusted_geo_proxy_cidrs)

    # Dev-only query override.
    use_query = settings.freemium_geo_query_override if allow_query_override is None else allow_query_override
    if use_query:
        q = _normalize_iso(request.query_params.get("country"))
        if q:
            return q

    # Trusted host-injected header only.
    if _peer_is_trusted(request, networks):
        header = _normalize_iso(request.headers.get(_HEADER))
        if header:
            return header

    # MaxMind fallback from client IP.
    ip = client_ip_from_request(request)
    iso = lookup_country_iso(ip)
    if iso:
        return iso
    return default
