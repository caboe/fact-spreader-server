"""Web session login and identity. The product API remains /v1; this is the browser shell."""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.ids import new_id, utcnow
from app.core.ratelimit import (
    LOGIN_PER_EMAIL_MINUTE,
    LOGIN_PER_IP_MINUTE,
    TOTP_PER_USER_MINUTE,
)
from app.core.security import hash_token, verify_password
from app.db.models import AuditLog, SessionToken, User
from app.db.session import get_session
from app.services.auth import (
    SESSION_COOKIE,
    SESSION_HOURS,
    TOTP_ISSUER,
    TOTP_REQUIRED_PERMISSIONS,
    Principal,
    authenticate_password,
    create_session,
    current_principal,
    decrypt_totp_secret,
    effective_permissions,
    encrypt_totp_secret,
    hash_ip,
    new_recovery_codes,
    require_session,
    totp_required,
    verify_reauth,
    verify_totp,
)

router = APIRouter(prefix="/api", tags=["web-auth"])
CurrentPrincipal = Annotated[Principal, Depends(current_principal)]
SessionPrincipal = Annotated[Principal, Depends(require_session)]


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def _limit(request: Request, key: str, limit: int) -> None:
    """Spend one auth attempt from the per-key budget (audit finding M2)."""
    limiter = getattr(request.app.state, "auth_limiter", None)
    if limiter is not None:
        await limiter.hit(key, limit=limit)


async def _check(request: Request, key: str, limit: int) -> None:
    limiter = getattr(request.app.state, "auth_limiter", None)
    if limiter is not None:
        await limiter.check(key, limit=limit)


async def _reset(request: Request, key: str) -> None:
    limiter = getattr(request.app.state, "auth_limiter", None)
    if limiter is not None:
        await limiter.reset(key)


def _audit(session: AsyncSession, *, actor_id: str, action: str) -> None:
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user",
            action=action,
            object_type="user",
            object_id=actor_id,
            detail={},
            created_at=utcnow(),
        )
    )


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=500)
    totp_code: str | None = Field(default=None, max_length=64)


class TotpSetupRequest(BaseModel):
    # Re-authentication: the account password, plus the current code when TOTP is already
    # active (re-enrollment). A stolen session alone cannot start a new enrollment.
    password: str = Field(min_length=1, max_length=500)
    code: str | None = Field(default=None, max_length=64)


class TotpConfirmRequest(BaseModel):
    password: str = Field(min_length=1, max_length=500)
    # The code from the new secret being enrolled.
    code: str = Field(min_length=6, max_length=64)
    # The current factor, only required when replacing an active enrollment.
    current_code: str | None = Field(default=None, max_length=64)


class TotpDisableRequest(BaseModel):
    password: str = Field(min_length=1, max_length=500)
    code: str = Field(min_length=6, max_length=64)


@router.post("/auth/login")
async def login(
    body: LoginRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> JSONResponse:
    email = body.email.casefold().strip()
    ip_key = f"login:ip:{_client_ip(request)}"
    email_key = f"login:email:{email}"
    # Only failures consume the budget, and the per-email budget is never consulted
    # before a correct password. Otherwise anyone could lock a known account out with
    # junk logins (regression reported by the 2026-12-07 retest).
    await _check(request, ip_key, LOGIN_PER_IP_MINUTE)

    async def _failed_attempt() -> None:
        try:
            await _limit(request, ip_key, LOGIN_PER_IP_MINUTE)
            await _limit(request, email_key, LOGIN_PER_EMAIL_MINUTE)
        except AppError as exc:
            if exc.status == 429 and user_for_audit is not None:
                _audit(session, actor_id=user_for_audit.id, action="auth_rate_limited")
                await session.commit()
            raise

    user = await authenticate_password(session, email, body.password)
    user_for_audit = user
    if user is None:
        await _failed_attempt()
        raise AppError(401, "invalid_credentials", "Email, password or TOTP code is incorrect.")
    effective = effective_permissions(user)
    setup_required = totp_required(effective) and not user.totp_enabled
    if user.totp_enabled:
        # The same 401 and detail are used for a wrong password, a missing code and a
        # wrong code. A distinct 403 "totp_required" told an attacker that the password
        # was correct (retest M2 password oracle). The shared detail names every
        # factor, so a wrong TOTP code is not misreported as a password/email error.
        invalid = AppError(401, "invalid_credentials", "Email, password or TOTP code is incorrect.")
        if not body.totp_code:
            await _failed_attempt()
            raise invalid
        valid, recovery = verify_totp(user, body.totp_code, request.app.state.settings)
        if not valid:
            await _failed_attempt()
            raise invalid
        if recovery:
            _audit(session, actor_id=user.id, action="recovery_code_used")
    await _reset(request, email_key)
    _audit(session, actor_id=user.id, action="user_login")
    client = request.client.host if request.client else "unknown"
    _token, raw, csrf = await create_session(
        session,
        user=user,
        user_agent=request.headers.get("User-Agent"),
        ip_hash=hash_ip(client, request.app.state.settings.app_secret_key.get_secret_value()),
    )
    await session.commit()
    permissions = effective
    if setup_required:
        permissions = permissions - TOTP_REQUIRED_PERMISSIONS
    payload = {
        "user": {
            "id": user.id,
            "email": user.email,
            "display_name": user.display_name,
            "permissions": sorted(permissions),
            # The direct mode is the instance side; this is the account side (D155).
            "direct_index_allowed": bool(user.direct_index_allowed),
        },
        "csrf_token": csrf,
        "totp_setup_required": setup_required,
        "totp_enabled": user.totp_enabled,
    }
    json_response = JSONResponse(content=payload)
    json_response.set_cookie(
        SESSION_COOKIE,
        raw,
        httponly=True,
        secure=request.app.state.settings.session_cookie_secure,
        samesite="lax",
        max_age=SESSION_HOURS * 3600,
        path="/",
    )
    return json_response


@router.get("/auth/session")
async def session_info(
    request: Request,
    principal: CurrentPrincipal,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, object]:
    """Return the signed-in user and the CSRF token for a reloaded browser page.

    The session cookie is HttpOnly, so the SPA cannot read the CSRF token from it after a
    reload. A GET is exempt from CSRF and returns the token the next mutation needs.
    """
    csrf = ""
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie:
        row = (
            await session.execute(
                select(SessionToken).where(SessionToken.token_hash == hash_token(cookie))
            )
        ).scalar_one_or_none()
        if row is not None and row.revoked_at is None:
            csrf = row.csrf_token
    user = await session.get(User, principal.user_id)
    effective: frozenset[str] = effective_permissions(user) if user is not None else frozenset()
    pending = totp_required(effective) and principal.totp_pending
    if pending:
        effective = effective - TOTP_REQUIRED_PERMISSIONS
    return {
        "user": {
            "id": principal.user_id,
            "email": principal.email,
            "display_name": principal.display_name,
            "permissions": sorted(effective),
            "direct_index_allowed": bool(user.direct_index_allowed) if user else False,
        },
        "csrf_token": csrf,
        "totp_setup_required": pending,
        "totp_enabled": principal.totp_enabled,
    }


@router.post("/auth/logout", status_code=204)
async def logout(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie:
        row = (
            await session.execute(
                select(SessionToken).where(SessionToken.token_hash == hash_token(cookie))
            )
        ).scalar_one_or_none()
        if row is not None:
            csrf = request.headers.get("X-CSRF-Token", "")
            if not csrf or not hmac.compare_digest(csrf, row.csrf_token):
                # Logout is state-changing and was the only cookie mutation without a CSRF
                # check (retest low finding).
                raise AppError(403, "csrf_failed", "The CSRF token is missing or invalid.")
            row.revoked_at = utcnow()
            _audit(session, actor_id=row.user_id, action="user_logout")
            await session.commit()
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.headers["Clear-Site-Data"] = '"cache", "cookies", "storage"'
    return response


async def _load_user(session: AsyncSession, principal: Principal) -> User:
    user = await session.get(User, principal.user_id)
    if user is None or not user.is_active:
        raise AppError(401, "authentication_required", "The user is not active.")
    return user


@router.post("/auth/totp/setup")
async def totp_setup(
    body: TotpSetupRequest,
    request: Request,
    principal: SessionPrincipal,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, str]:
    """Stage a new TOTP secret; the active secret stays valid until ``confirm``.

    Session-only plus password/TOTP re-authentication: a device token, an API key, or a
    stolen cookie alone cannot replace the owner's second factor (audit finding H3).
    """
    import pyotp

    await _limit(request, f"totp:{principal.user_id}", TOTP_PER_USER_MINUTE)
    user = await _load_user(session, principal)
    verify_reauth(
        user,
        password=body.password,
        code=body.code,
        settings=request.app.state.settings,
    )
    secret = pyotp.random_base32()
    # Never overwrite the active factor here: a caller who cannot confirm must not be able
    # to lock the owner out. ``totp_enabled`` and ``totp_secret_enc`` are unchanged.
    user.totp_pending_enc = encrypt_totp_secret(request.app.state.settings, secret)
    user.updated_at = utcnow()
    _audit(session, actor_id=user.id, action="totp_setup_started")
    await session.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=TOTP_ISSUER)
    return {"secret": secret, "otpauth_uri": uri}


@router.post("/auth/totp/confirm")
async def totp_confirm(
    body: TotpConfirmRequest,
    request: Request,
    principal: SessionPrincipal,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, object]:
    import pyotp

    await _limit(request, f"totp:{principal.user_id}", TOTP_PER_USER_MINUTE)
    user = await _load_user(session, principal)
    verify_reauth(
        user,
        password=body.password,
        code=body.current_code,
        settings=request.app.state.settings,
    )
    if not user.totp_pending_enc:
        raise AppError(422, "totp_not_setup", "Start TOTP setup first.")
    pending = decrypt_totp_secret(request.app.state.settings, user.totp_pending_enc)
    if not pyotp.TOTP(pending).verify(body.code.strip(), valid_window=1):
        raise AppError(401, "invalid_totp", "The TOTP code is invalid.")
    plain, hashed = new_recovery_codes()
    user.totp_secret_enc = user.totp_pending_enc
    user.totp_pending_enc = None
    user.totp_last_counter = None
    user.totp_enabled = True
    user.totp_recovery_codes = hashed
    user.updated_at = utcnow()
    _audit(session, actor_id=user.id, action="totp_enabled")
    await session.commit()
    return {"enabled": True, "recovery_codes": plain}


@router.post("/auth/totp/disable")
async def totp_disable(
    body: TotpDisableRequest,
    request: Request,
    principal: SessionPrincipal,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, bool]:
    await _limit(request, f"totp:{principal.user_id}", TOTP_PER_USER_MINUTE)
    user = await _load_user(session, principal)
    if not verify_password(body.password, user.password_hash):
        raise AppError(401, "invalid_credentials", "The password is incorrect.")
    valid, _recovery = verify_totp(user, body.code, request.app.state.settings, single_use=False)
    if not valid:
        raise AppError(401, "invalid_totp", "The TOTP or recovery code is invalid.")
    user.totp_enabled = False
    user.totp_secret_enc = None
    user.totp_pending_enc = None
    user.totp_last_counter = None
    user.totp_recovery_codes = []
    user.updated_at = utcnow()
    _audit(session, actor_id=user.id, action="totp_disabled")
    await session.commit()
    return {"enabled": False}


@router.get("/me")
async def me(principal: CurrentPrincipal) -> dict[str, object]:
    return {
        "id": principal.user_id,
        "email": principal.email,
        "display_name": principal.display_name,
        "permissions": sorted(principal.permissions),
        "via": principal.via,
        "totp_enabled": principal.totp_enabled,
    }
