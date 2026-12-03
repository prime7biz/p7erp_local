import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from app.common.jwt_compat import JWTError, jwt
from sqlalchemy import select
from sqlalchemy import func

from app.common.auth import (
    create_access_token,
    get_current_user,
    get_current_user_optional,
    hash_password,
    verify_password,
    verify_password_constant_time,
)
from app.common.client_ip import client_ip_from_request
from app.common.login_lockout import (
    clear_staff_failed_login,
    enforce_login_rate_limit,
    record_staff_failed_login,
    staff_ip_lock_active,
    staff_lock_active,
)
from app.common.tenant_feature_keys import is_single_session_enforced, with_effective_default_flags
from app.common.email_service import (
    send_forgot_password_email,
    send_password_changed_notification_email,
    send_registration_confirmation_email,
    send_staff_welcome_email,
)
from app.common.authz import ensure_user_is_tenant_admin
from app.config import get_settings
from app.database import get_db
from app.models import Tenant, TenantSubscription, User, Role
from app.modules.auth.me_schema import MeResponse
from app.modules.auth.legal_acceptance import CURRENT_LEGAL_ACCEPTANCE_VERSION
from app.modules.audit.service import log_action, log_action_best_effort
from app.common.plan_enforcer import assert_can_add_user
from app.modules.auth.session_service import (
    ENDED_LOGOUT,
    ENDED_PASSWORD_RESET,
    close_open_sessions,
    close_session_by_sid,
    create_login_session,
    device_label_from_ua,
    new_device_alerts_enabled,
    new_session_id,
)
from app.common.username import generate_unique_username_for_tenant
from app.external_access.feature_flags import (
    is_customer_portal_enabled,
    is_financier_portal_enabled,
    is_supplier_portal_enabled,
)
from app.modules.auth.schemas import (
    ForgotPasswordRequest,
    HandoffRedeemRequest,
    MessageResponse,
    RegisterRequest,
    ResetPasswordRequest,
    ResolveTenantRequest,
    ResolveTenantResponse,
    TokenResponse,
    UserResponse,
)
from app.modules.company_login.handoff import issue_handoff_code, redeem_handoff_code
from app.modules.company_login.host import company_login_urls_enabled, extract_slug_from_host
from app.modules.staff_invite.schemas import AcceptStaffInviteRequest
from app.modules.staff_invite.service import accept_staff_invitation
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/auth", tags=["auth"])
PASSWORD_RESET_EXPIRE_MINUTES = 60
PASSWORD_RESET_TOKEN_USE = "password_reset"
logger = logging.getLogger(__name__)


async def _send_email_quietly(label: str, user_id: int, send_fn, **kwargs) -> None:
    """Background task: send an email after the response; SMTP failures are only logged."""
    try:
        await send_fn(**kwargs)
    except Exception as exc:
        logger.warning("%s email failed for user_id=%s: %s", label, user_id, exc)


def _request_ip_ua(request: Request | None) -> tuple[str | None, str | None]:
    if request is None:
        return None, None
    ip = client_ip_from_request(request)
    ua = (request.headers.get("user-agent") or "").strip() or None
    return (ip or None), ua


def _create_password_reset_token(*, user: User, expires_at: datetime) -> str:
    settings = get_settings()
    payload = {
        "sub": str(user.id),
        "tenant_id": user.tenant_id,
        "use": PASSWORD_RESET_TOKEN_USE,
        "jti": secrets.token_urlsafe(24),
        "exp": expires_at,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def _hash_reset_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _decode_password_reset_token(token: str) -> dict:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired token")


async def _resolve_user_for_forgot_password(
    db: AsyncSession,
    *,
    email: str,
    company_code: str | None,
) -> tuple[User | None, Tenant | None]:
    normalized_email = email.strip().lower()
    normalized_company_code = (company_code or "").strip().lower() or None

    if normalized_company_code:
        tenant_result = await db.execute(
            select(Tenant).where(
                func.lower(Tenant.company_code) == normalized_company_code,
                Tenant.is_active.is_(True),
                Tenant.deleted_at.is_(None),
            ).limit(1)
        )
        tenant = tenant_result.scalar_one_or_none()
        if not tenant:
            return None, None
        user_result = await db.execute(
            select(User).where(
                User.tenant_id == tenant.id,
                User.is_active.is_(True),
                func.lower(User.email) == normalized_email,
            ).limit(1)
        )
        return user_result.scalar_one_or_none(), tenant

    # Email-only: same address may exist in multiple tenants — pick the most recently active user
    # (last_login DESC NULLS LAST, then highest id). JWT reset token still carries tenant_id for /reset-password.
    matches = await db.execute(
        select(User, Tenant)
        .join(Tenant, Tenant.id == User.tenant_id)
        .where(
            func.lower(User.email) == normalized_email,
            User.is_active.is_(True),
            Tenant.is_active.is_(True),
            Tenant.deleted_at.is_(None),
        )
        .order_by(User.last_login.desc().nulls_last(), User.id.desc())
        .limit(5)
    )
    rows = matches.all()
    if not rows:
        return None, None
    user, tenant = rows[0]
    return user, tenant


@router.post("/resolve-tenant", response_model=ResolveTenantResponse)
async def resolve_tenant_public(
    body: ResolveTenantRequest,
    db: AsyncSession = Depends(get_db),
):
    """Public: validate company code and return non-sensitive tenant info for the unified login UI."""
    cc = body.company_code.strip()
    if not cc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="company_code is required")
    tenant_result = await db.execute(
        select(Tenant).where(
            func.lower(Tenant.company_code) == cc.lower(),
            Tenant.is_active.is_(True),
            Tenant.deleted_at.is_(None),
        ).limit(1)
    )
    tenant = tenant_result.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    available = ["staff", "admin"]
    if is_customer_portal_enabled(tenant):
        available.append("customer")
    if is_financier_portal_enabled(tenant):
        available.append("financier")
    if is_supplier_portal_enabled(tenant):
        available.append("supplier")
    return ResolveTenantResponse(
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        company_code=tenant.company_code,
        logo_url=tenant.logo,
        available_roles=available,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Login: company_code (or companyCode) + username + password. Accepts raw JSON; no Pydantic body to avoid 422."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON body")
    if not isinstance(body, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Body must be a JSON object")
    password = body.get("password")
    if not password or not isinstance(password, str):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="password is required")
    # Accept both snake_case (P7) and camelCase (reference)
    company_code = (body.get("company_code") or body.get("companyCode") or "").strip() or None
    tenant_id = body.get("tenant_id")
    if tenant_id is not None and not isinstance(tenant_id, int):
        try:
            tenant_id = int(tenant_id)
        except (TypeError, ValueError):
            tenant_id = None
    username = (body.get("username") or "").strip() or None
    email = (body.get("email") or "").strip() or None
    login_as_raw = (body.get("login_as") or body.get("loginAs") or "").strip().lower() or None

    if login_as_raw in ("customer", "financier"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Use POST /api/external/auth/login for customer or financier portal access",
        )

    host_slug = extract_slug_from_host(request.headers.get("host")) if company_login_urls_enabled() else None
    host_tenant_id = getattr(request.state, "company_login_tenant_id", None)

    if not company_code and tenant_id is None and host_tenant_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide company_code or tenant_id")
    if not username and not email:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide email or username")

    await enforce_login_rate_limit(
        request,
        company_key=company_code or str(tenant_id or host_tenant_id or host_slug or ""),
        scope="staff",
    )

    tenant = None
    if company_code:
        tenant_result = await db.execute(
            select(Tenant).where(
                func.lower(Tenant.company_code) == company_code.lower(),
                Tenant.is_active.is_(True),
                Tenant.deleted_at.is_(None),
            ).limit(1)
        )
        tenant = tenant_result.scalar_one_or_none()
    elif tenant_id is not None:
        tenant_result = await db.execute(
            select(Tenant).where(
                Tenant.id == tenant_id,
                Tenant.is_active.is_(True),
                Tenant.deleted_at.is_(None),
            )
        )
        tenant = tenant_result.scalar_one_or_none()
    elif host_tenant_id is not None:
        # Company slug host: allow login without company_code when Host maps to an active tenant.
        tenant_result = await db.execute(
            select(Tenant).where(
                Tenant.id == int(host_tenant_id),
                Tenant.is_active.is_(True),
                Tenant.deleted_at.is_(None),
            )
        )
        tenant = tenant_result.scalar_one_or_none()
    # When Host is a company slug, company_code / tenant_id must match that Host tenant.
    if tenant is not None and host_tenant_id is not None and int(tenant.id) != int(host_tenant_id):
        await verify_password_constant_time(password, None)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not tenant:
        await verify_password_constant_time(password, None)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    user_query = select(User).where(User.tenant_id == tenant.id, User.is_active.is_(True))
    if username:
        un = username.strip()
        # Many clients put an email in the "username" field; accept that shape.
        if "@" in un:
            user_query = user_query.where(func.lower(User.email) == un.lower())
        else:
            user_query = user_query.where(
                User.username.isnot(None),
                func.lower(User.username) == un.lower(),
            )
    elif email:
        em = email.strip().lower()
        user_query = user_query.where(func.lower(User.email) == em)
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide email or username")
    user_result = await db.execute(user_query.limit(1))
    user = user_result.scalar_one_or_none()
    password_ok = await verify_password_constant_time(password, user.password_hash if user else None)
    ip_address, user_agent = _request_ip_ua(request)
    if not user:
        # Tenant is known; log an anonymous failed attempt without revealing whether the user exists.
        await log_action_best_effort(
            db,
            tenant_id=tenant.id,
            action="LOGIN_FAILED",
            user_id=None,
            resource="auth",
            details="Unknown username or email",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    account_locked = staff_lock_active(user)
    ip_locked = await staff_ip_lock_active(user, request)
    if account_locked or ip_locked:
        # Only reveal the lock to someone who already proved the password.
        if password_ok:
            await log_action_best_effort(
                db,
                tenant_id=user.tenant_id,
                action="LOGIN_BLOCKED_IP" if (ip_locked and not account_locked) else "LOGIN_LOCKED",
                user_id=user.id,
                resource="auth",
                details="Login blocked while account or IP lock is active",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account temporarily locked due to failed login attempts",
            )
        await log_action_best_effort(
            db,
            tenant_id=user.tenant_id,
            action="LOGIN_FAILED",
            user_id=user.id,
            resource="auth",
            details=f"Wrong password while locked (attempts={int(user.failed_login_count or 0)})",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    if not password_ok:
        await record_staff_failed_login(db, user, request)
        became_locked = user.locked_at is not None
        await log_action_best_effort(
            db,
            tenant_id=user.tenant_id,
            action="LOGIN_FAILED",
            user_id=user.id,
            resource="auth",
            details=f"Wrong password (attempts={int(user.failed_login_count or 0)})",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        if became_locked:
            await log_action_best_effort(
                db,
                tenant_id=user.tenant_id,
                action="LOGIN_LOCKED",
                user_id=user.id,
                resource="auth",
                details=f"Account locked after {int(user.failed_login_count or 0)} failed attempts",
                ip_address=ip_address,
                user_agent=user_agent,
            )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    await clear_staff_failed_login(db, user, request)

    role_row = await db.execute(select(Role).where(Role.id == user.role_id, Role.tenant_id == tenant.id).limit(1))
    role_obj = role_row.scalar_one_or_none()
    is_admin = role_obj is not None and role_obj.name.lower() == "admin"

    if login_as_raw == "admin" and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account does not have admin privileges",
        )
    if login_as_raw != "admin" and is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin accounts must use the Tenant admin login option",
        )

    # Lock the user row so concurrent logins cannot race session version / session rows.
    locked = await db.execute(select(User).where(User.id == user.id).with_for_update())
    user = locked.scalar_one()
    user.last_login = datetime.utcnow()
    session_version: int | None = None
    single_session = is_single_session_enforced(tenant.feature_flags)
    if single_session:
        user.auth_session_version = int(user.auth_session_version or 0) + 1
        session_version = user.auth_session_version
    sid = new_session_id()
    await db.flush()
    _session_row, new_device_alert = await create_login_session(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        session_id=sid,
        session_version=session_version,
        ip_address=ip_address,
        user_agent=user_agent,
        supersede_others=single_session,
    )
    await log_action_best_effort(
        db,
        tenant_id=user.tenant_id,
        action="LOGIN",
        user_id=user.id,
        resource="auth",
        details="Staff login",
        ip_address=ip_address,
        user_agent=user_agent,
    )
    if new_device_alert and new_device_alerts_enabled():
        from app.common.email_service import send_new_login_alert_email
        from app.common.geoip_lookup import lookup_ip_location

        background_tasks.add_task(
            _send_email_quietly,
            "New login alert",
            user.id,
            send_new_login_alert_email,
            to_email=user.email,
            recipient_name=user.first_name or user.username or user.email,
            ip_address=ip_address,
            device_label=device_label_from_ua(user_agent),
            location=lookup_ip_location(ip_address),
        )
    token = create_access_token(
        subject=user.id,
        session_version=session_version,
        tenant_id=tenant.id,
        session_id=sid,
    )
    handoff = await issue_handoff_code(
        db,
        tenant=tenant,
        user=user,
        session_id=sid,
        session_version=session_version,
        impersonator_admin_id=getattr(request.state, "impersonator_admin_id", None),
    )
    return TokenResponse(access_token=token, tenant_id=tenant.id, handoff=handoff)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """End this user's session on the server, so the token stops working even if a copy was kept.

    Raising auth_session_version invalidates every token issued before it (only checked while
    single-session enforcement is on, which is the default). A platform admin who is
    impersonating the user only ends the impersonation in the browser; the user stays signed in.
    """
    if getattr(request.state, "impersonator_admin_id", None) is None:
        user.auth_session_version = int(user.auth_session_version or 0) + 1
        await db.flush()
        ip_address, user_agent = _request_ip_ua(request)
        await close_session_by_sid(
            db,
            tenant_id=user.tenant_id,
            user_id=user.id,
            session_id=getattr(request.state, "auth_session_id", None),
            reason=ENDED_LOGOUT,
        )
        await log_action_best_effort(
            db,
            tenant_id=user.tenant_id,
            action="LOGOUT",
            user_id=user.id,
            resource="auth",
            details="Staff logout",
            ip_address=ip_address,
            user_agent=user_agent,
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/accept-staff-invite", response_model=TokenResponse)
async def accept_staff_invite_public(
    request: Request,
    body: AcceptStaffInviteRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Public: accept staff invitation and return internal JWT (same as login)."""
    await enforce_login_rate_limit(request, company_key="staff_invite", scope="staff_invite")
    host_tenant_id = getattr(request.state, "company_login_tenant_id", None)
    user, tenant = await accept_staff_invitation(
        db,
        token=body.token,
        password=body.password,
        first_name=body.first_name,
        last_name=body.last_name,
    )
    # Defense-in-depth: invite accept on a company slug host must match that Host tenant.
    if host_tenant_id is not None and int(tenant.id) != int(host_tenant_id):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    background_tasks.add_task(
        _send_email_quietly,
        "Staff welcome",
        user.id,
        send_staff_welcome_email,
        to_email=user.email,
        recipient_name=user.first_name or user.email,
        tenant_name=tenant.name,
        company_code=tenant.company_code,
    )
    try:
        await log_action(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            action="STAFF_INVITE_ACCEPTED",
            resource="auth",
        )
    except Exception as exc:
        logger.warning("Staff invite accept audit failed: %s", exc)
    session_version: int | None = None
    single_session = is_single_session_enforced(tenant.feature_flags)
    if single_session:
        user.auth_session_version = int(user.auth_session_version or 0) + 1
        session_version = user.auth_session_version
        await db.flush()
    sid = new_session_id()
    ip_address, user_agent = _request_ip_ua(request)
    await create_login_session(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        session_id=sid,
        session_version=session_version,
        ip_address=ip_address,
        user_agent=user_agent,
        supersede_others=single_session,
    )  # invite accept: first login baseline, ignore new-device flag
    token = create_access_token(
        subject=user.id,
        session_version=session_version,
        tenant_id=tenant.id,
        session_id=sid,
    )
    handoff = await issue_handoff_code(
        db,
        tenant=tenant,
        user=user,
        session_id=sid,
        session_version=session_version,
        impersonator_admin_id=None,
    )
    return TokenResponse(access_token=token, tenant_id=tenant.id, handoff=handoff)


@router.post("/handoff/redeem", response_model=TokenResponse)
async def redeem_company_login_handoff(
    request: Request,
    body: HandoffRedeemRequest,
    db: AsyncSession = Depends(get_db),
):
    """Public: exchange a single-use handoff code on the matching company slug host only."""
    await enforce_login_rate_limit(request, company_key="handoff_redeem", scope="handoff_redeem")
    data = await redeem_handoff_code(db, code=body.code, host=request.headers.get("host"))
    return TokenResponse(**data)


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(
    request: Request,
    body: RegisterRequest,
    background_tasks: BackgroundTasks,
    current_user: User | None = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
):
    """Register a new user under a tenant with admin-controlled access by default."""
    settings = get_settings()
    # Lock tenant first to prevent concurrent double-bootstrap.
    tenant = (
        await db.execute(
            select(Tenant)
            .where(Tenant.id == body.tenant_id, Tenant.deleted_at.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

    user_count_result = await db.execute(
        select(func.count()).select_from(User).where(User.tenant_id == body.tenant_id)
    )
    user_count = int(user_count_result.scalar() or 0)
    is_bootstrap = user_count == 0
    pending_activation = False
    clear_tenant_bootstrap_hash = False

    if not tenant.is_active:
        # Pending factory: allow only first-user bootstrap with the per-tenant token
        # (no env_key / is_dev_like fallback) and a pending_activation subscription.
        sub = (
            await db.execute(
                select(TenantSubscription).where(
                    TenantSubscription.tenant_id == tenant.id,
                    TenantSubscription.status == "pending_activation",
                )
            )
        ).scalar_one_or_none()
        tenant_hash = (tenant.bootstrap_token_hash or "").strip() or None
        supplied = (request.headers.get("X-Bootstrap-Key") or "").strip() or (body.bootstrap_key or "").strip()
        if not (is_bootstrap and tenant_hash and sub and supplied and await verify_password(supplied, tenant_hash)):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
        clear_tenant_bootstrap_hash = True
        pending_activation = True
    else:
        if is_bootstrap:
            supplied = (request.headers.get("X-Bootstrap-Key") or "").strip() or (body.bootstrap_key or "").strip()
            env_key = (getattr(settings, "bootstrap_registration_key", None) or "").strip()
            tenant_hash = (tenant.bootstrap_token_hash or "").strip() or None

            if tenant_hash:
                if not supplied or not await verify_password(supplied, tenant_hash):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Bootstrap token required or invalid",
                    )
                clear_tenant_bootstrap_hash = True
            elif env_key:
                if supplied != env_key:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Bootstrap registration key required or invalid",
                    )
            else:
                # Production / non-dev: never allow open first-user register without a key.
                app_env = (settings.app_env or "").lower()
                is_dev_like = app_env in {"dev", "development", "local", "test", "testing"}
                if not is_dev_like:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Bootstrap registration key required",
                    )
        if not is_bootstrap and not getattr(settings, "allow_public_registration", False):
            if current_user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required for registration",
                )
            await ensure_user_is_tenant_admin(db, current_user, tenant.id)
        if not is_bootstrap:
            await assert_can_add_user(db, tenant.id)
    if is_bootstrap and not body.accepted_legal_terms:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Legal terms acceptance is required to register this tenant",
        )

    email_norm = str(body.email).strip().lower()
    existing = await db.execute(
        select(User).where(User.tenant_id == body.tenant_id, func.lower(User.email) == email_norm)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered for this tenant")
    role_name = "admin" if is_bootstrap else "user"
    role_result = await db.execute(
        select(Role).where(Role.tenant_id == body.tenant_id, Role.name == role_name).limit(1)
    )
    role = role_result.scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tenant has no roles; contact admin")
    uname = (body.username or "").strip() or None
    if uname:
        exists_un = await db.execute(
            select(User).where(
                User.tenant_id == body.tenant_id,
                User.username.isnot(None),
                func.lower(User.username) == uname.lower(),
            ).limit(1)
        )
        if exists_un.scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Username already in use for this tenant")
    if not uname:
        uname = await generate_unique_username_for_tenant(db, body.tenant_id, email_norm)
    user = User(
        tenant_id=body.tenant_id,
        role_id=role.id,
        email=email_norm,
        username=uname,
        password_hash=await hash_password(body.password),
        first_name=body.first_name,
        last_name=body.last_name,
        # Company registrant is the protected Super Admin identity (flag OFF until cutover).
        authority_class="SUPER" if is_bootstrap else None,
        is_tenant_super_admin=bool(is_bootstrap),
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    if is_bootstrap:
        acceptance_version = (body.legal_acceptance_version or "").strip() or CURRENT_LEGAL_ACCEPTANCE_VERSION
        tenant.legal_acceptance_version = acceptance_version
        if tenant.legal_pack_region is None and (tenant.country_code or "").strip():
            # Legacy tenant created before packs existed: record the pack that applies today.
            from app.modules.billing_catalog.legal_packs import resolve_legal_pack

            _pack = await resolve_legal_pack(db, tenant.country_code)
            tenant.legal_pack_region = _pack.pack_region
            tenant.legal_country_code = _pack.country_code
        tenant.legal_accepted_at = datetime.now(UTC).replace(tzinfo=None)
        tenant.legal_accepted_by_email = email_norm
        await log_action(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            action="TENANT_LEGAL_ACCEPTANCE",
            resource="tenant",
            details=f"{acceptance_version}::{body.email}",
        )
    if is_bootstrap and clear_tenant_bootstrap_hash:
        tenant.bootstrap_token_hash = None
    # Pending factory accounts wait for Super Admin activation — do not send "account is ready".
    if not pending_activation:
        background_tasks.add_task(
            _send_email_quietly,
            "Registration confirmation",
            user.id,
            send_registration_confirmation_email,
            to_email=user.email,
            recipient_name=user.first_name or user.username or user.email,
            tenant_name=tenant.name,
            company_code=tenant.company_code,
        )
    return UserResponse(
        id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        is_active=user.is_active,
    )


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(
    request: Request,
    body: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    await enforce_login_rate_limit(request, company_key=str(body.email), scope="forgot_password")
    user, tenant = await _resolve_user_for_forgot_password(
        db,
        email=str(body.email),
        company_code=body.company_code,
    )
    if user and tenant:
        expires_at = datetime.utcnow() + timedelta(minutes=PASSWORD_RESET_EXPIRE_MINUTES)
        reset_token = _create_password_reset_token(user=user, expires_at=expires_at)
        user.password_reset_token_hash = _hash_reset_token(reset_token)
        user.password_reset_expires_at = expires_at
        await db.flush()
        # Sent after the response (and after the token is committed), so response time no
        # longer depends on SMTP or reveals whether the account exists.
        background_tasks.add_task(
            _send_email_quietly,
            "Forgot password",
            user.id,
            send_forgot_password_email,
            to_email=user.email,
            reset_token=reset_token,
            recipient_name=user.first_name or user.username or user.email,
        )
        try:
            await log_action(
                db,
                tenant_id=tenant.id,
                user_id=user.id,
                action="FORGOT_PASSWORD_REQUESTED",
                resource="auth",
            )
        except Exception as exc:
            logger.warning("Forgot password audit log failed for user_id=%s: %s", user.id, exc)
    return MessageResponse(message="If an account exists for this email, password reset instructions have been sent.")


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    body: ResetPasswordRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    token_plain = (body.token or "").strip()
    payload = _decode_password_reset_token(token_plain)
    if payload.get("use") != PASSWORD_RESET_TOKEN_USE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token")
    sub = payload.get("sub")
    try:
        user_id = int(sub) if sub is not None else 0
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token")
    tid_claim = payload.get("tenant_id")
    user_result = await db.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))
    user = user_result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token")
    if tid_claim is not None and int(tid_claim) != user.tenant_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token")
    if not user.password_reset_token_hash or user.password_reset_expires_at is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token")
    if user.password_reset_expires_at < datetime.utcnow():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reset link expired")
    if _hash_reset_token(token_plain) != user.password_reset_token_hash:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token")
    user.password_hash = await hash_password(body.new_password)
    tenant_result = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_result.scalar_one_or_none()
    if tenant and is_single_session_enforced(tenant.feature_flags):
        user.auth_session_version = int(user.auth_session_version or 0) + 1
    user.password_reset_token_hash = None
    user.password_reset_expires_at = None
    await db.flush()
    await close_open_sessions(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        reason=ENDED_PASSWORD_RESET,
    )
    if tenant:
        await log_action(
            db,
            tenant_id=tenant.id,
            user_id=user.id,
            action="PASSWORD_RESET_COMPLETED",
            resource="auth",
        )
    background_tasks.add_task(
        _send_email_quietly,
        "Password changed notification",
        user.id,
        send_password_changed_notification_email,
        to_email=user.email,
        recipient_name=user.first_name or user.username or user.email,
    )
    return MessageResponse(message="Password updated")


@router.get("/me", response_model=MeResponse)
async def me(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return current user and tenant (name, tenant_type). Call with Bearer token and X-Tenant-Id."""
    from sqlalchemy import select
    from app.models import Tenant

    tenant_result = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_result.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
    role_result = await db.execute(select(Role).where(Role.id == user.role_id).limit(1))
    role_obj = role_result.scalar_one_or_none()
    role_name = role_obj.name if role_obj else ""
    role_permissions = role_obj.permissions if role_obj and isinstance(role_obj.permissions, dict) else {}
    flags = with_effective_default_flags(tenant.feature_flags)
    from app.common.authority.policy import effective_authority_payload

    authority = await effective_authority_payload(db, user, feature_flags=flags)
    return MeResponse(
        user_id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        tenant_name=tenant.name,
        tenant_type=tenant.tenant_type,
        company_code=tenant.company_code,
        feature_flags=flags,
        role_name=role_name,
        role_permissions=role_permissions,
        authority_classes_enabled=bool(authority.get("authority_classes_enabled")),
        authority_class=authority.get("authority_class"),
        is_tenant_super_admin=bool(authority.get("is_tenant_super_admin")),
        module_grants=list(authority.get("module_grants") or []),
        available_modules=list(authority.get("available_modules") or []),
        can_view_pnl_balance_sheet=bool(authority.get("can_view_pnl_balance_sheet", True)),
    )
