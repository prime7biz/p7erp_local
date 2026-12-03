"""Single-use session handoff codes (SHA-256 at rest, 30s TTL, no sv bump on redeem)."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import create_access_token
from app.common.rls import bind_session_bypass, bind_session_tenant
from app.models import Tenant, User
from app.models.company_login import LoginHandoffCode
from app.modules.company_login.host import (
    build_company_host,
    company_login_urls_enabled,
    extract_slug_from_host,
)

HANDOFF_TTL_SECONDS = 30
_GENERIC_FAIL = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid or expired handoff code",
)
_SESSION_SUPERSEDED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail={
        "code": "session_superseded",
        "message": "Session has been replaced by a newer login",
    },
)


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


async def purge_expired_handoff_codes(db: AsyncSession, *, limit: int = 200) -> int:
    """Best-effort cleanup of expired unused codes (login-path / redeem)."""
    now = datetime.utcnow()
    result = await db.execute(
        delete(LoginHandoffCode).where(
            LoginHandoffCode.expires_at < now,
            LoginHandoffCode.used_at.is_(None),
        )
    )
    return int(result.rowcount or 0)


async def issue_handoff_code(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    session_id: str,
    session_version: int | None,
    impersonator_admin_id: int | None = None,
) -> dict[str, str] | None:
    """Return ``{host, code}`` when kill-switch on + slug set + not impersonation; else None."""
    if not company_login_urls_enabled():
        return None
    if impersonator_admin_id is not None:
        return None
    slug = (tenant.login_subdomain or "").strip().lower()
    if not slug:
        return None
    if user.tenant_id != tenant.id:
        return None

    # Best-effort cleanup. A savepoint keeps a lock timeout or deadlock from
    # aborting the login transaction, which already holds the session row.
    try:
        async with db.begin_nested():
            await purge_expired_handoff_codes(db)
    except Exception:
        try:
            await db.execute(text("SELECT 1"))
        except Exception:
            from app.database import safe_async_session_rollback

            await safe_async_session_rollback(db)
            raise

    raw = secrets.token_urlsafe(32)  # 256-bit
    row = LoginHandoffCode(
        tenant_id=tenant.id,
        user_id=user.id,
        code_hash=_hash_code(raw),
        target_slug=slug,
        session_id=session_id,
        session_version=session_version,
        expires_at=datetime.utcnow() + timedelta(seconds=HANDOFF_TTL_SECONDS),
        used_at=None,
    )
    db.add(row)
    await db.flush()
    return {"host": build_company_host(slug), "code": raw}


async def redeem_handoff_code(
    db: AsyncSession,
    *,
    code: str,
    host: str | None,
) -> dict:
    """Atomic redeem on matching slug host. Returns TokenResponse-shaped dict."""
    if not company_login_urls_enabled():
        raise _GENERIC_FAIL
    host_slug = extract_slug_from_host(host)
    if not host_slug:
        raise _GENERIC_FAIL
    raw = (code or "").strip()
    if not raw or len(raw) > 128:
        raise _GENERIC_FAIL

    await bind_session_bypass(db)
    code_hash = _hash_code(raw)
    now = datetime.utcnow()

    # Peek first for sv-superseded messaging (still generic for used/expired/wrong host).
    peek = (
        await db.execute(select(LoginHandoffCode).where(LoginHandoffCode.code_hash == code_hash).limit(1))
    ).scalar_one_or_none()
    if peek is None:
        raise _GENERIC_FAIL
    if peek.target_slug != host_slug:
        raise _GENERIC_FAIL
    if peek.used_at is not None or peek.expires_at <= now:
        raise _GENERIC_FAIL

    await bind_session_tenant(db, peek.tenant_id)
    user = (
        await db.execute(
            select(User).where(User.id == peek.user_id, User.tenant_id == peek.tenant_id, User.is_active.is_(True))
        )
    ).scalar_one_or_none()
    if user is None:
        raise _GENERIC_FAIL

    stored_sv = peek.session_version
    if stored_sv is not None and int(user.auth_session_version or 0) != int(stored_sv):
        raise _SESSION_SUPERSEDED

    result = await db.execute(
        update(LoginHandoffCode)
        .where(
            LoginHandoffCode.id == peek.id,
            LoginHandoffCode.used_at.is_(None),
            LoginHandoffCode.expires_at > now,
            LoginHandoffCode.target_slug == host_slug,
        )
        .values(used_at=now)
        .returning(LoginHandoffCode.id)
    )
    if result.scalar_one_or_none() is None:
        raise _GENERIC_FAIL

    tenant = (
        await db.execute(
            select(Tenant).where(
                Tenant.id == peek.tenant_id,
                Tenant.is_active.is_(True),
                Tenant.deleted_at.is_(None),
                Tenant.login_subdomain == host_slug,
            )
        )
    ).scalar_one_or_none()
    if tenant is None:
        raise _GENERIC_FAIL

    # Re-issue JWT with SAME sid/sv — the only no-bump path.
    token = create_access_token(
        subject=user.id,
        session_version=stored_sv,
        tenant_id=tenant.id,
        session_id=peek.session_id,
    )
    return {"access_token": token, "token_type": "bearer", "tenant_id": tenant.id, "handoff": None}
