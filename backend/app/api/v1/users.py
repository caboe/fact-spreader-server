"""User administration: roles, explicit grants and denials, catalog and per-user limits.

The permissions themselves are computed per request in ``app.services.auth`` (PROTOCOL
§1.1); this module only records the inputs and enforces the escalation, target and
last-admin guards.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import (
    PermissionCatalog,
    PermissionInfo,
    UserCreateRequest,
    UserInfo,
    UserPasswordResetRequest,
    UserUpdateRequest,
)
from app.contracts.enums import PERMISSIONS, ROLE_TEMPLATES
from app.core.errors import AppError
from app.core.ids import new_id, utcnow
from app.core.security import hash_password, validate_password
from app.db.models import ApiKey, AuditLog, DeviceToken, SessionToken, User
from app.db.session import get_session
from app.services.auth import (
    TOTP_REQUIRED_PERMISSIONS,
    Principal,
    effective_permissions,
    require_permission,
)

router = APIRouter(prefix="/v1", tags=["users"])
UsersManage = Annotated[Principal, Depends(require_permission("users:manage"))]

# The catalog order is the order the console shows; it is the order of ``PERMISSIONS``.
# Roles are listed in template order, not alphabetically.
ROLE_ORDER = ("admin", "editor", "researcher", "user")


async def _session_users_manage(principal: UsersManage) -> Principal:
    """Credential resets need a browser session in addition to users:manage.

    The dependency runs before body validation, so a bearer key is refused with a stable
    403 instead of a validation error (retest H3 residual).
    """
    if principal.via != "session":
        raise AppError(
            403,
            "session_required",
            "This action needs a signed-in browser session, not a bearer credential.",
        )
    return principal


SessionUsersManage = Annotated[Principal, Depends(_session_users_manage)]


def _assert_can_manage(principal: Principal, target: User) -> None:
    """A manager may not act on an account holding permissions the manager lacks.

    ``users:manage`` is a separate operator grant, so the default operator holds every
    permission and passes; an explicitly delegated manager cannot reset an admin (finding
    M3).
    """
    if not effective_permissions(target) <= set(principal.permissions):
        raise AppError(
            403,
            "permission_denied",
            "A manager cannot change a user with permissions they do not hold.",
        )


def _info(user: User) -> UserInfo:
    return UserInfo(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        roles=list(user.roles or []),
        permissions=list(user.permissions or []),
        effective_permissions=sorted(effective_permissions(user)),
        denied_permissions=list(user.denied_permissions or []),
        requests_per_day=user.requests_per_day,
        text_chars=user.text_chars,
        max_file_bytes=user.max_file_bytes,
        max_batch_files=user.max_batch_files,
        is_active=user.is_active,
        totp_enabled=user.totp_enabled,
        llm_budget_usd=float(user.llm_budget_usd),
        direct_index_allowed=bool(user.direct_index_allowed),
        direct_index_allowed_by=user.direct_index_allowed_by,
        direct_index_allowed_at=user.direct_index_allowed_at,
    )


def _validate_grants(
    principal: Principal,
    roles: list[str],
    permissions: list[str],
    denied_permissions: list[str] | None = None,
) -> None:
    """Validate the requested role, grant and denial lists (PROTOCOL §1.1).

    A manager can only hand out or take away rights they hold themselves. An explicit
    grant and an explicit denial for the same permission are a contradiction and are
    refused; a role plus a denial is the intended way to remove one right from a template.
    """
    unknown_roles = sorted(set(roles) - set(ROLE_TEMPLATES))
    if unknown_roles:
        raise AppError(422, "unknown_role", f"Unknown roles: {', '.join(unknown_roles)}")
    unknown_permissions = sorted(set(permissions) - set(PERMISSIONS))
    if unknown_permissions:
        raise AppError(
            422,
            "unknown_permission",
            f"Unknown permissions: {', '.join(unknown_permissions)}",
        )
    denied = set(denied_permissions or [])
    unknown_denied = sorted(denied - set(PERMISSIONS))
    if unknown_denied:
        raise AppError(
            422,
            "unknown_permission",
            f"Unknown denied permissions: {', '.join(unknown_denied)}",
        )
    conflicting = sorted(set(permissions) & denied)
    if conflicting:
        raise AppError(
            422,
            "conflicting_permission",
            f"A permission cannot be both granted and denied: {', '.join(conflicting)}",
        )
    granted = set(permissions)
    for role in roles:
        granted.update(ROLE_TEMPLATES[role])
    if not granted <= set(principal.permissions):
        raise AppError(
            403,
            "permission_denied",
            "A manager cannot grant a permission they do not hold.",
        )


@router.get("/permissions", response_model=PermissionCatalog)
async def list_permissions(principal: UsersManage) -> PermissionCatalog:
    """The permission catalog the admin console builds its editor from (PROTOCOL §1.1).

    Only the backend catalog is authoritative. The console derives the role list, the
    tri-state controls and the effective preview from this response, so a new permission or
    a changed template cannot drift into a second definition in TypeScript.
    """
    return PermissionCatalog(
        data=[
            PermissionInfo(
                name=name,
                roles=[role for role in ROLE_ORDER if name in ROLE_TEMPLATES[role]],
                totp_required=name in TOTP_REQUIRED_PERMISSIONS,
            )
            for name in PERMISSIONS
        ]
    )


@router.get("/users")
async def list_users(
    principal: UsersManage,
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    rows = (
        (await session.execute(select(User).order_by(User.created_at).limit(limit))).scalars().all()
    )
    return {"data": [_info(row).model_dump(mode="json") for row in rows]}


@router.post("/users", status_code=201)
async def create_user(
    body: UserCreateRequest,
    principal: UsersManage,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserInfo:
    if not body.roles:
        body.roles = ["user"]
    _validate_grants(principal, body.roles, body.permissions)
    email = body.email.casefold().strip()
    existing = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        raise AppError(409, "email_exists", "A user with this email exists.")
    validate_password(body.password, email)
    now = utcnow()
    user = User(
        id=new_id("usr"),
        email=email,
        display_name=body.display_name,
        password_hash=hash_password(body.password),
        roles=body.roles,
        permissions=body.permissions,
        denied_permissions=[],
        is_active=True,
        llm_budget_usd=(
            Decimal(str(body.llm_budget_usd)).quantize(Decimal("0.000001"))
            if body.llm_budget_usd is not None
            else Decimal("15.000000")
        ),
        created_at=now,
        updated_at=now,
    )
    session.add(user)
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="user_created",
            object_type="user",
            object_id=user.id,
            detail={"roles": body.roles},
            created_at=now,
        )
    )
    await session.commit()
    return _info(user)


async def _guard_last_admin(
    session: AsyncSession,
    user: User,
    *,
    roles: list[str],
    active: bool,
    denied_permissions: list[str] | None = None,
) -> None:
    """Refuse to leave the instance without an active administrator.

    Removing the last admin lockout is unrecoverable without database access (audit low
    finding: no protection against removing the last admin).
    """
    was_admin = "admin" in (user.roles or []) and user.is_active
    # An admin whose permissions are denied is no longer a usable administrator even if the
    # role string remains (retest low finding).
    stripped = bool(set(denied_permissions or []) & set(PERMISSIONS))
    stays_admin = "admin" in roles and active and not stripped
    if not was_admin or stays_admin:
        return
    remaining = (
        await session.execute(
            select(func.count(User.id)).where(
                User.id != user.id,
                User.is_active.is_(True),
                User.roles.contains(["admin"]),
            )
        )
    ).scalar_one()
    if int(remaining) == 0:
        raise AppError(
            409,
            "last_admin",
            "The instance needs at least one active administrator.",
        )


@router.patch("/users/{user_id}")
async def update_user(
    user_id: str,
    body: UserUpdateRequest,
    principal: UsersManage,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserInfo:
    user = await session.get(User, user_id)
    if user is None:
        raise AppError(404, "not_found", "The user does not exist.")
    _assert_can_manage(principal, user)
    previous_direct_index = bool(user.direct_index_allowed)
    next_direct_index = (
        previous_direct_index if body.direct_index_allowed is None else body.direct_index_allowed
    )
    if next_direct_index != previous_direct_index and not principal.has("config:manage"):
        # The flag changes who may approve documents; an unchanged value is allowed so a
        # delegated manager can still edit other fields (PROTOCOL §8.5, D155).
        raise AppError(
            403,
            "permission_denied",
            "Changing direct indexing allowance needs config:manage.",
        )
    if next_direct_index != previous_direct_index:
        user.direct_index_allowed = next_direct_index
        user.direct_index_allowed_by = principal.user_id
        user.direct_index_allowed_at = utcnow()
    roles = list(user.roles or []) if body.roles is None else body.roles
    permissions = list(user.permissions or []) if body.permissions is None else body.permissions
    previous_denied = set(user.denied_permissions or [])
    next_denied = (
        list(user.denied_permissions or [])
        if body.denied_permissions is None
        else body.denied_permissions
    )
    _validate_grants(principal, roles, permissions, next_denied)
    # An unchanged denial may name a right the manager does not hold: it was already in
    # force before the manager was allowed to touch this account, and leaving it alone must
    # not block an unrelated limit edit. Adding or removing one is a change to the account's
    # effective rights, so it needs the same authority as a grant.
    if not (set(next_denied) ^ previous_denied) <= set(principal.permissions):
        raise AppError(
            403,
            "permission_denied",
            "A manager cannot change a denial for a permission they do not hold.",
        )
    next_active = user.is_active if body.is_active is None else body.is_active
    await _guard_last_admin(
        session,
        user,
        roles=roles,
        active=bool(next_active),
        denied_permissions=next_denied,
    )
    if body.display_name is not None:
        user.display_name = body.display_name
    user.roles = roles
    user.permissions = permissions
    if body.denied_permissions is not None:
        user.denied_permissions = body.denied_permissions
    for field in ("requests_per_day", "text_chars", "max_file_bytes", "max_batch_files"):
        value = getattr(body, field)
        if value is not None:
            if value < 1:
                raise AppError(422, "invalid_limit", f"{field} must be positive.")
            setattr(user, field, value)
    if body.llm_budget_usd is not None:
        previous_budget = user.llm_budget_usd
        user.llm_budget_usd = Decimal(str(body.llm_budget_usd)).quantize(Decimal("0.000001"))
        if previous_budget != user.llm_budget_usd:
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    actor_id=principal.user_id,
                    actor_type="user",
                    action="user_budget_changed",
                    object_type="user",
                    object_id=user.id,
                    detail={
                        "previous_usd": float(previous_budget),
                        "llm_budget_usd": float(user.llm_budget_usd),
                    },
                    created_at=utcnow(),
                )
            )
    if body.is_active is not None:
        user.is_active = body.is_active
    user.updated_at = utcnow()
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="user_updated",
            object_type="user",
            object_id=user.id,
            detail={
                "roles": roles,
                "permissions": permissions,
                "denied_permissions": next_denied,
                "direct_index_allowed": bool(user.direct_index_allowed),
                "previous_direct_index_allowed": previous_direct_index,
                "direct_index_allowed_by": user.direct_index_allowed_by,
                "direct_index_allowed_at": (
                    user.direct_index_allowed_at.isoformat()
                    if user.direct_index_allowed_at is not None
                    else None
                ),
            },
            created_at=utcnow(),
        )
    )
    await session.commit()
    return _info(user)


@router.post("/users/{user_id}/password", status_code=204)
async def reset_password(
    user_id: str,
    body: UserPasswordResetRequest,
    principal: SessionUsersManage,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Set a new password without email and end every existing session of that user.

    ``users:manage`` is a privileged permission, so the resetter has TOTP; the target does
    not need an email address. Every credential that could survive the reset is revoked:
    sessions, API keys and device tokens. TOTP recovery codes are cleared so an old code
    cannot be used to sign in with the new password (findings M3 and M4).
    """
    user = await session.get(User, user_id)
    if user is None:
        raise AppError(404, "not_found", "The user does not exist.")
    _assert_can_manage(principal, user)
    validate_password(body.password, user.email)
    user.password_hash = hash_password(body.password)
    user.updated_at = utcnow()
    now = utcnow()
    sessions = (
        await session.execute(
            select(SessionToken).where(
                SessionToken.user_id == user.id, SessionToken.revoked_at.is_(None)
            )
        )
    ).scalars()
    for token in sessions:
        token.revoked_at = now
    keys = (
        await session.execute(
            select(ApiKey).where(ApiKey.user_id == user.id, ApiKey.revoked_at.is_(None))
        )
    ).scalars()
    revoked_keys = 0
    for key in keys:
        key.revoked_at = now
        revoked_keys += 1
    devices = (
        await session.execute(
            select(DeviceToken).where(
                DeviceToken.user_id == user.id, DeviceToken.revoked_at.is_(None)
            )
        )
    ).scalars()
    revoked_devices = 0
    for device in devices:
        device.revoked_at = now
        revoked_devices += 1
    recovery_codes_cleared = len(user.totp_recovery_codes or [])
    user.totp_recovery_codes = []
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="user_password_reset",
            object_type="user",
            object_id=user.id,
            detail={
                "api_keys_revoked": revoked_keys,
                "devices_revoked": revoked_devices,
                "recovery_codes_cleared": recovery_codes_cleared,
            },
            created_at=now,
        )
    )
    await session.commit()


@router.post("/users/{user_id}/totp/reset", status_code=204)
async def reset_totp(
    user_id: str,
    principal: SessionUsersManage,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Remove a user's TOTP factor so they must enrol again on the next login.

    PROTOCOL §1.1 names TOTP reset as a ``users:manage`` action. It is the recovery path
    when a user loses their authenticator and recovery codes; it never grants a session.
    """
    user = await session.get(User, user_id)
    if user is None:
        raise AppError(404, "not_found", "The user does not exist.")
    _assert_can_manage(principal, user)
    user.totp_enabled = False
    user.totp_secret_enc = None
    user.totp_pending_enc = None
    user.totp_last_counter = None
    user.totp_recovery_codes = []
    user.updated_at = utcnow()
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="user_totp_reset",
            object_type="user",
            object_id=user.id,
            detail={},
            created_at=utcnow(),
        )
    )
    await session.commit()
