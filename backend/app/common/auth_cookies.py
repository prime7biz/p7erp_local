"""HttpOnly refresh-token cookies (env AUTH_REFRESH_COOKIE_ENABLED, default off).

With the flag on, the long-lived refresh token lives in a cookie that page JavaScript cannot read,
so an XSS bug cannot copy it to another machine. Any request that relies on the cookie must also
send ``X-Requested-With: p7``: SameSite=Strict stops other sites from sending the cookie, and the
custom header forces a CORS preflight that only origins listed in CORS_ORIGINS can pass.
"""

from __future__ import annotations

from fastapi import HTTPException, Request, Response, status

from app.config import get_settings

EXTERNAL_REFRESH_COOKIE_NAME = "p7_ext_refresh"
# Browser-visible path of the portal auth routes; the cookie is sent to these URLs only.
EXTERNAL_REFRESH_COOKIE_PATH = "/api/external/auth"
CSRF_HEADER_NAME = "X-Requested-With"
CSRF_HEADER_VALUE = "p7"

_SAMESITE_VALUES = ("strict", "lax", "none")


def refresh_cookie_enabled() -> bool:
    return bool(get_settings().auth_refresh_cookie_enabled)


def _cookie_samesite() -> str:
    value = (get_settings().auth_cookie_samesite or "").strip().lower()
    return value if value in _SAMESITE_VALUES else "strict"


def _cookie_secure(samesite: str) -> bool:
    # Browsers drop SameSite=None cookies that are not Secure.
    return bool(get_settings().auth_cookie_secure) or samesite == "none"


def _cookie_domain() -> str | None:
    """Host-only when empty. Fail closed if company login URLs are on and domain is a parent cookie domain."""
    domain = (get_settings().auth_cookie_domain or "").strip() or None
    if domain and bool(get_settings().company_login_urls_enabled):
        base = (get_settings().company_login_base_domain or "prime7erp.com").strip().lower().lstrip(".")
        normalized = domain.lower()
        # Leading-dot parent of the company base (e.g. .prime7erp.com) would leak cookies across slugs.
        if normalized == f".{base}" or normalized == base:
            raise RuntimeError(
                "AUTH_COOKIE_DOMAIN must not be a parent of COMPANY_LOGIN_BASE_DOMAIN while "
                "COMPANY_LOGIN_URLS_ENABLED is true (use host-only cookies)"
            )
    return domain


def has_csrf_header(request: Request) -> bool:
    return (request.headers.get(CSRF_HEADER_NAME) or "").strip().lower() == CSRF_HEADER_VALUE


def require_csrf_header(request: Request) -> None:
    if not has_csrf_header(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing {CSRF_HEADER_NAME} header",
        )


def read_external_refresh_cookie(request: Request) -> str | None:
    return (request.cookies.get(EXTERNAL_REFRESH_COOKIE_NAME) or "").strip() or None


def set_external_refresh_cookie(response: Response, token: str) -> None:
    samesite = _cookie_samesite()
    try:
        domain = _cookie_domain()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    response.set_cookie(
        key=EXTERNAL_REFRESH_COOKIE_NAME,
        value=token,
        max_age=int(get_settings().external_jwt_refresh_expire_days) * 86400,
        path=EXTERNAL_REFRESH_COOKIE_PATH,
        domain=domain,
        secure=_cookie_secure(samesite),
        httponly=True,
        samesite=samesite,
    )


def clear_external_refresh_cookie(response: Response) -> None:
    samesite = _cookie_samesite()
    try:
        domain = _cookie_domain()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    response.delete_cookie(
        key=EXTERNAL_REFRESH_COOKIE_NAME,
        path=EXTERNAL_REFRESH_COOKIE_PATH,
        domain=domain,
        secure=_cookie_secure(samesite),
        httponly=True,
        samesite=samesite,
    )
