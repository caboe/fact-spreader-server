"""Authentication and server-side permission checks (PROTOCOL §1.1)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import PERMISSIONS, ROLE_TEMPLATES
from app.core.config import Settings
from app.core.errors import AppError, permission_denied
from app.core.ids import new_id, utcnow
from app.core.security import (
    SecretBox,
    hash_password,
    hash_token,
    new_api_key,
    new_csrf_token,
    verify_password,
)
from app.db.models import ApiKey, DeviceToken, SessionToken, User
from app.db.session import get_session

SESSION_COOKIE = "fs_session"
SESSION_HOURS = 12
# A key or device is touched at most this often; committing on every request would add
# a write per read for a display-only timestamp.
TOUCH_INTERVAL = timedelta(minutes=5)
TOTP_ISSUER = "Fact Spreader"
TOTP_STEP_SECONDS = 30
# A real Argon2 hash of a value nobody knows. ``authenticate_password`` verifies against it
# when the email does not exist, so an unknown account costs the same as a wrong password
# and the response time does not enumerate users (audit finding M2).
DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$6tO5JTzbTJrd8MsTBaFycQ$"
    "7HF2lM1rA84K+rsEkIO+zJGLLok1foSwSTg/VixC8eU"
)
TOTP_REQUIRED_PERMISSIONS = frozenset(
    {
        "config:manage",
        "methodology:manage",
        "users:manage",
        "documents:review",
        "quality:read",
        "federation:manage",
        "devices:manage",
    }
)


@dataclass(frozen=True)
class Principal:
    user_id: str
    principal_id: str
    email: str
    display_name: str
    permissions: frozenset[str]
    api_key_id: str | None = None
    via: str = "session"
    totp_enabled: bool = True
    totp_pending: bool = False

    def has(self, permission: str) -> bool:
        return permission in self.permissions


def effective_permissions(user: User) -> frozenset[str]:
    granted = {
        permission for role in (user.roles or []) for permission in ROLE_TEMPLATES.get(role, ())
    }
    granted.update(user.permissions or [])
    return frozenset(granted & set(PERMISSIONS)) - set(user.denied_permissions or [])


def _authentication_error(detail: str) -> AppError:
    return AppError(
        401,
        "authentication_required",
        detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def authenticate(request: Request, session: AsyncSession) -> Principal:
    authorization = request.headers.get("Authorization", "")
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        return await _authenticate_token(session, token)
    # LightRAG clients send their token in X-API-Key (PROTOCOL §1.1); accept it with the
    # same prefix, permission and revocation rules as a bearer credential.
    api_key_header = request.headers.get("X-API-Key", "").strip()
    if api_key_header:
        return await _authenticate_token(session, api_key_header)
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie:
        return await _authenticate_session(request, session, cookie)
    raise _authentication_error("A bearer token, X-API-Key or session is required.")


async def _authenticate_token(session: AsyncSession, token: str) -> Principal:
    if token.startswith("fc_dev_"):
        return await _authenticate_device(session, token)
    if not token.startswith("fc_live_"):
        raise _authentication_error("Unknown credential type.")
    row = (
        await session.execute(
            select(ApiKey, User)
            .join(User, User.id == ApiKey.user_id)
            .where(ApiKey.key_hash == hash_token(token))
        )
    ).first()
    if row is None:
        raise _authentication_error("The API key is invalid.")
    key, user = row
    now = utcnow()
    if key.revoked_at is not None or (key.expires_at is not None and key.expires_at <= now):
        raise _authentication_error("The API key is expired or revoked.")
    if not user.is_active:
        raise _authentication_error("The user is inactive.")
    permissions = frozenset(key.permissions) & effective_permissions(user)
    if key.last_used_at is None or now - key.last_used_at >= TOUCH_INTERVAL:
        key.last_used_at = now
        await session.commit()
    return Principal(
        user_id=user.id,
        principal_id=f"key_{key.id}",
        email=user.email,
        display_name=user.display_name,
        permissions=permissions,
        api_key_id=key.id,
        via="api_key",
    )


async def _authenticate_device(session: AsyncSession, token: str) -> Principal:
    row = (
        await session.execute(
            select(DeviceToken, User)
            .join(User, User.id == DeviceToken.user_id)
            .where(DeviceToken.token_hash == hash_token(token))
        )
    ).first()
    if row is None:
        raise _authentication_error("The device token is invalid.")
    device, user = row
    now = utcnow()
    if device.revoked_at is not None or not user.is_active:
        raise _authentication_error("The device token is revoked or the user is inactive.")
    permissions = frozenset(device.permissions) & effective_permissions(user)
    if device.api_key_id is not None:
        # A device minted by a bearer credential is bound to that key: revoking the key or
        # letting it expire cuts the device immediately, and the device never holds more
        # than the key did (findings M4 and hard invariant 9).
        key = await session.get(ApiKey, device.api_key_id)
        if (
            key is None
            or key.revoked_at is not None
            or (key.expires_at is not None and key.expires_at <= now)
        ):
            raise _authentication_error("The API key that created the device is no longer valid.")
        permissions = permissions & frozenset(key.permissions)
    if device.last_seen_at is None or now - device.last_seen_at >= TOUCH_INTERVAL:
        device.last_seen_at = now
        await session.commit()
    return Principal(
        user_id=user.id,
        principal_id=f"dev_{device.id}",
        email=user.email,
        display_name=user.display_name,
        permissions=permissions,
        api_key_id=device.api_key_id,
        via="device",
    )


async def _authenticate_session(request: Request, session: AsyncSession, cookie: str) -> Principal:
    row = (
        await session.execute(
            select(SessionToken, User)
            .join(User, User.id == SessionToken.user_id)
            .where(SessionToken.token_hash == hash_token(cookie))
        )
    ).first()
    if row is None:
        raise _authentication_error("The session is invalid.")
    token, user = row
    now = utcnow()
    if token.revoked_at is not None or token.expires_at <= now:
        raise _authentication_error("The session is expired.")
    if not user.is_active:
        raise _authentication_error("The user is inactive.")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        csrf = request.headers.get("X-CSRF-Token", "")
        if not csrf or not hmac.compare_digest(csrf, token.csrf_token):
            raise AppError(403, "csrf_failed", "The CSRF token is missing or invalid.")
    token.last_seen_at = now
    permissions = effective_permissions(user)
    pending = totp_required(permissions) and not user.totp_enabled
    if pending:
        permissions = permissions - TOTP_REQUIRED_PERMISSIONS
    return Principal(
        user_id=user.id,
        principal_id=f"usr_{user.id}",
        email=user.email,
        display_name=user.display_name,
        permissions=permissions,
        via="session",
        totp_enabled=user.totp_enabled,
        totp_pending=pending,
    )


def require_permission(permission: str) -> Callable[..., Awaitable[Principal]]:
    async def dependency(
        request: Request,
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> Principal:
        principal = await authenticate(request, session)
        if principal.totp_pending and permission in TOTP_REQUIRED_PERMISSIONS:
            raise AppError(
                403,
                "totp_setup_required",
                "Enable TOTP before using this permission.",
            )
        if not principal.has(permission):
            raise permission_denied(f"The credential needs {permission}.")
        return principal

    return dependency


def require_any_permission(primary: str, secondary: str) -> Callable[..., Awaitable[Principal]]:
    """Allow either permission; used for the two-permission federation page.

    The two literals stay in the closure so the permission matrix can read them.
    """

    async def dependency(
        request: Request,
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> Principal:
        principal = await authenticate(request, session)
        granted = [name for name in (primary, secondary) if principal.has(name)]
        if granted:
            return principal
        if (
            principal.totp_pending
            and {
                primary,
                secondary,
            }
            & TOTP_REQUIRED_PERMISSIONS
        ):
            raise AppError(
                403,
                "totp_setup_required",
                "Enable TOTP before using this permission.",
            )
        raise permission_denied(f"The credential needs {primary} or {secondary}.")

    return dependency


async def current_principal(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Principal:
    return await authenticate(request, session)


async def require_session(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
    """Only a signed-in browser session may change credentials or mint device tokens.

    API keys and device tokens are bearer credentials: if one could call these endpoints it
    could persist itself, re-enroll TOTP, or rotate its owner's factors (audit findings H3
    and M4). Browser-session state-changing calls still go through CSRF validation.
    """
    if principal.via != "session":
        raise AppError(
            403,
            "session_required",
            "This action needs a signed-in browser session, not a bearer credential.",
        )
    return principal


def verify_reauth(
    user: User,
    *,
    password: str,
    code: str | None,
    settings: Settings,
) -> None:
    """Re-authenticate a session before a credential change.

    The account password is always required. When TOTP is already active, a current TOTP or
    recovery code is required too, so a stolen session cookie alone cannot replace the
    second factor (audit finding H3). Recovery codes stay single-use.
    """
    if not verify_password(password, user.password_hash):
        raise AppError(401, "invalid_credentials", "The password is incorrect.")
    if user.totp_enabled:
        if not code:
            raise AppError(401, "invalid_totp", "A current TOTP or recovery code is required.")
        valid, _recovery = verify_totp(user, code, settings, single_use=False)
        if not valid:
            raise AppError(401, "invalid_totp", "The TOTP or recovery code is invalid.")


API_KEY_LIMIT_FIELDS = ("requests_per_day", "text_chars", "max_file_bytes", "max_batch_files")


async def create_api_key(
    session: AsyncSession,
    *,
    user: User,
    name: str,
    permissions: list[str] | None = None,
    limits: dict[str, int] | None = None,
    expires_at: datetime | None = None,
    llm_budget_usd: Decimal | None = None,
) -> tuple[ApiKey, str]:
    """Create a key scoped to the owner.

    Permissions are intersected with the owner's effective permissions, so an API key can
    never carry more rights than its user (hard invariant 9). Limits may only tighten: the
    enforcement path takes the minimum of key, user and deployment default.
    """
    plaintext, prefix, digest = new_api_key()
    now = utcnow()
    allowed = effective_permissions(user)
    requested = set(permissions) if permissions is not None else allowed
    limit_values = {
        field: int(limits[field])
        for field in API_KEY_LIMIT_FIELDS
        if limits is not None and limits.get(field) is not None
    }
    key = ApiKey(
        id=new_id("key"),
        user_id=user.id,
        name=name,
        key_hash=digest,
        key_prefix=prefix,
        permissions=sorted(requested & allowed),
        llm_budget_usd=llm_budget_usd,
        created_at=now,
        expires_at=expires_at,
        **limit_values,
    )
    session.add(key)
    await session.flush()
    return key, plaintext


async def create_session(
    session: AsyncSession,
    *,
    user: User,
    user_agent: str | None,
    ip_hash: str | None,
) -> tuple[SessionToken, str, str]:
    raw = new_csrf_token() + new_csrf_token()
    csrf = new_csrf_token()
    now = utcnow()
    token = SessionToken(
        id=new_id("ses"),
        user_id=user.id,
        token_hash=hash_token(raw),
        csrf_token=csrf,
        user_agent=(user_agent or "")[:500] or None,
        ip_hash=ip_hash,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(hours=SESSION_HOURS),
    )
    session.add(token)
    await session.flush()
    return token, raw, csrf


async def authenticate_password(session: AsyncSession, email: str, password: str) -> User | None:
    user = (
        await session.execute(select(User).where(User.email == email.casefold().strip()))
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        # Spend the same Argon2 work as a real password check so response timing does not
        # reveal whether the account exists (audit finding M2). Argon2 is synchronous and
        # expensive, so it runs off the event loop; otherwise an unknown email would be a
        # cheap event-loop DoS (retest low finding).
        await asyncio.to_thread(verify_password, password, DUMMY_PASSWORD_HASH)
        return None
    valid = await asyncio.to_thread(verify_password, password, user.password_hash)
    if not valid:
        return None
    return user


def all_permissions() -> list[str]:
    return list(PERMISSIONS)


def hash_ip(ip: str, secret: str) -> str:
    return hashlib.sha256(f"{secret}:{ip}".encode()).hexdigest()


def make_password_hash(password: str) -> str:
    return hash_password(password)


def user_is_privileged(principal: Principal) -> bool:
    return bool(
        principal.permissions
        & {
            "config:manage",
            "users:manage",
            "documents:review",
            "quality:read",
            "federation:manage",
        }
    )


def settings_supported_languages(settings: Settings) -> list[str]:
    return list(settings.supported_languages)


def totp_required(permissions: list[str] | frozenset[str]) -> bool:
    return bool(TOTP_REQUIRED_PERMISSIONS & set(permissions))


def encrypt_totp_secret(settings: Settings, secret: str) -> bytes:
    return SecretBox(settings.secret_material).encrypt(secret)


def decrypt_totp_secret(settings: Settings, encrypted: bytes) -> str:
    return SecretBox(settings.secret_material).decrypt(encrypted)


def new_recovery_codes(count: int = 8) -> tuple[list[str], list[str]]:
    import secrets

    # 16 random bytes (128 bit) per code. The stored value is a SHA-256 hash; at this
    # entropy a salt is not the limiting factor (audit finding M2: the old codes had 40
    # bit).
    plain = [f"fc-rec-{secrets.token_hex(16)}" for _ in range(count)]
    return plain, [hash_token(code) for code in plain]


def verify_totp(
    user: User, code: str, settings: Settings, *, single_use: bool = True
) -> tuple[bool, bool]:
    """Return ``(valid, used_recovery_code)``.

    ``single_use`` additionally rejects a TOTP code whose time step was already accepted,
    which stops a captured login code from opening a second session inside its window
    (audit finding M2). Re-authentication for a credential change passes ``False`` so the
    code that just opened the session can be used for the change itself.
    """
    import pyotp

    code = code.strip()
    if not code:
        return False, False
    if user.totp_enabled and user.totp_secret_enc:
        secret = decrypt_totp_secret(settings, user.totp_secret_enc)
        totp = pyotp.TOTP(secret)
        current_counter = int(time.time() // TOTP_STEP_SECONDS)
        for offset in (0, -1, 1):
            counter = current_counter + offset
            if totp.at(counter * TOTP_STEP_SECONDS) == code:
                if single_use:
                    if user.totp_last_counter is not None and counter <= user.totp_last_counter:
                        return False, False
                    user.totp_last_counter = counter
                elif user.totp_last_counter is None or counter > user.totp_last_counter:
                    # Re-authentication must never move the replay counter backwards: a
                    # code from an older window would otherwise become usable again
                    # (retest low finding).
                    user.totp_last_counter = counter
                return True, False
    # Recovery codes are always single-use regardless of ``single_use``.
    hashed = hash_token(code)
    codes = list(user.totp_recovery_codes or [])
    if hashed in codes:
        codes.remove(hashed)
        user.totp_recovery_codes = codes
        return True, True
    return False, False
