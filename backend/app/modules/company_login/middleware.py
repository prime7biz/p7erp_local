"""Host ↔ JWT / X-Tenant-Id binding on company slug hosts (kill-switch gated)."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send
from sqlalchemy import select

from app.common.jwt_compat import JWTError, jwt
from app.config import get_settings
from app.external_access.constants import JWT_CLAIM_TENANT, JWT_CLAIM_TYPE, JWT_VALUE_EXTERNAL
from app.models import Tenant
from app.modules.company_login.host import company_login_urls_enabled, extract_slug_from_host

_FORBIDDEN_BODY = b'{"detail":"Not found"}'


def _bearer_token(headers: dict[str, str]) -> str | None:
    auth = (headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return None


def _decode_payload_unchecked(token: str) -> dict | None:
    settings = get_settings()
    try:
        return jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"verify_aud": False},
        )
    except JWTError:
        return None


async def _resolve_host_tenant_id(slug: str) -> int | None:
    from app.common.rls import bind_session_bypass
    from app.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        await bind_session_bypass(db)
        row = (
            await db.execute(
                select(Tenant.id)
                .where(
                    Tenant.login_subdomain == slug,
                    Tenant.is_active.is_(True),
                    Tenant.deleted_at.is_(None),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        return int(row) if row is not None else None


def _forbidden() -> Response:
    return Response(content=_FORBIDDEN_BODY, status_code=403, media_type="application/json")


class CompanyLoginHostMiddleware:
    """When kill-switch is ON and Host is a company slug host, bind tenant and deny mismatches.

    Pure ASGI (not BaseHTTPMiddleware) so GZip / streaming stay correct.
    Fully inert when ``COMPANY_LOGIN_URLS_ENABLED`` is false.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if not company_login_urls_enabled():
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or ""
        if not (path.startswith("/api/v1") or path.startswith("/api/external")):
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive=receive)
        slug = extract_slug_from_host(request.headers.get("host"))
        if not slug:
            await self.app(scope, receive, send)
            return

        host_tenant_id = await _resolve_host_tenant_id(slug)
        scope.setdefault("state", {})
        # Starlette request.state is backed by scope["state"]
        request.state.company_login_slug = slug
        request.state.company_login_tenant_id = host_tenant_id

        token = _bearer_token({k.lower(): v for k, v in request.headers.items()})
        x_tenant = (request.headers.get("x-tenant-id") or "").strip() or None

        if token:
            payload = _decode_payload_unchecked(token)
            if payload is not None:
                typ = payload.get("typ")
                if typ == "platform_admin" or payload.get("aud") == "platform-admin":
                    await _forbidden()(scope, receive, send)
                    return
                claim_tid = payload.get("tid")
                if claim_tid is None and payload.get(JWT_CLAIM_TYPE) == JWT_VALUE_EXTERNAL:
                    claim_tid = payload.get(JWT_CLAIM_TENANT)
                if claim_tid is not None:
                    try:
                        claim_tid_i = int(claim_tid)
                    except (TypeError, ValueError):
                        await _forbidden()(scope, receive, send)
                        return
                    if host_tenant_id is None or claim_tid_i != host_tenant_id:
                        await _forbidden()(scope, receive, send)
                        return

        if x_tenant is not None:
            try:
                x_tid = int(x_tenant)
            except (TypeError, ValueError):
                await _forbidden()(scope, receive, send)
                return
            if host_tenant_id is None or x_tid != host_tenant_id:
                await _forbidden()(scope, receive, send)
                return

        await self.app(scope, receive, send)
