"""Web API-key management (PROTOCOL §11.3).

Only a browser session may create or revoke a key. An API key must not mint a successor
that survives its own revocation, so this surface rejects bearer and device credentials.
Keys are always scoped to the signed-in user and are shown once.
"""

from __future__ import annotations

from datetime import UTC
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import ApiKeyCreate, ApiKeyCreated, ApiKeyInfo
from app.contracts.enums import PERMISSIONS
from app.core.errors import AppError
from app.core.ids import new_id, utcnow
from app.db.models import ApiKey, AuditLog, UsageEvent, User
from app.db.session import get_session
from app.services.auth import API_KEY_LIMIT_FIELDS, Principal, create_api_key, current_principal

router = APIRouter(prefix="/api/api-keys", tags=["web-api-keys"])
CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


async def session_principal(principal: CurrentPrincipal) -> Principal:
    if principal.via != "session":
        raise AppError(
            403,
            "session_required",
            "API keys can only be managed from a signed-in browser session.",
        )
    if principal.totp_pending:
        raise AppError(403, "totp_required", "Enable TOTP before managing API keys.")
    return principal


SessionPrincipal = Annotated[Principal, Depends(session_principal)]


def _info(row: ApiKey, spent_usd: float = 0.0) -> ApiKeyInfo:
    spent = round(float(spent_usd), 6)
    return ApiKeyInfo(
        id=row.id,
        name=row.name,
        key_prefix=row.key_prefix,
        permissions=list(row.permissions or []),
        requests_per_day=row.requests_per_day,
        text_chars=row.text_chars,
        max_file_bytes=row.max_file_bytes,
        max_batch_files=row.max_batch_files,
        llm_budget_usd=(float(row.llm_budget_usd) if row.llm_budget_usd is not None else None),
        spent_usd=spent,
        remaining_usd=(
            round(float(row.llm_budget_usd) - spent, 6) if row.llm_budget_usd is not None else None
        ),
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
    )


@router.get("", response_model=list[ApiKeyInfo])
async def list_api_keys(
    principal: SessionPrincipal,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[ApiKeyInfo]:
    rows = (
        (
            await session.execute(
                select(ApiKey)
                .where(ApiKey.user_id == principal.user_id)
                .order_by(ApiKey.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    spent_rows = (
        await session.execute(
            select(UsageEvent.api_key_id, func.coalesce(func.sum(UsageEvent.cost_usd), 0))
            .where(
                UsageEvent.user_id == principal.user_id,
                UsageEvent.created_at >= month_start,
                UsageEvent.api_key_id.isnot(None),
            )
            .group_by(UsageEvent.api_key_id)
        )
    ).all()
    spent = {str(key_id): float(value) for key_id, value in spent_rows}
    return [_info(row, spent.get(row.id, 0.0)) for row in rows]


@router.post("", status_code=201, response_model=ApiKeyCreated)
async def create_web_api_key(
    body: ApiKeyCreate,
    principal: SessionPrincipal,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ApiKeyCreated:
    name = body.name.strip()
    if not name:
        raise AppError(422, "invalid_input", "The key name must not be empty.")
    requested = (
        set(body.permissions) if body.permissions is not None else set(principal.permissions)
    )
    unknown = sorted(requested - set(PERMISSIONS))
    if unknown:
        raise AppError(422, "unknown_permission", f"Unknown permissions: {', '.join(unknown)}")
    if not requested <= set(principal.permissions):
        raise AppError(403, "permission_denied", "An API key cannot exceed its owner.")
    expires_at = body.expires_at
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= utcnow():
            raise AppError(422, "invalid_expiry", "The expiry must be in the future.")
    user = await session.get(User, principal.user_id)
    if user is None:
        raise AppError(401, "authentication_required", "The user is inactive.")
    limits: dict[str, int] = {
        field: int(getattr(body, field))
        for field in API_KEY_LIMIT_FIELDS
        if getattr(body, field) is not None
    }
    key, plaintext = await create_api_key(
        session,
        user=user,
        name=name,
        permissions=sorted(requested),
        limits=limits,
        expires_at=expires_at,
        llm_budget_usd=(
            Decimal(str(body.llm_budget_usd)) if body.llm_budget_usd is not None else None
        ),
    )
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="api_key_created",
            object_type="api_key",
            object_id=key.id,
            detail={
                "name": key.name,
                "key_prefix": key.key_prefix,
                "permissions": list(key.permissions),
                "expires_at": expires_at.isoformat() if expires_at else None,
                "llm_budget_usd": body.llm_budget_usd,
            },
            created_at=utcnow(),
        )
    )
    await session.commit()
    return ApiKeyCreated(key=_info(key), token=plaintext)


@router.delete("/{key_id}", status_code=204)
async def revoke_api_key(
    key_id: str,
    principal: SessionPrincipal,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    row = await session.get(ApiKey, key_id)
    if row is None or row.user_id != principal.user_id:
        raise AppError(404, "not_found", "The API key does not exist.")
    if row.revoked_at is None:
        row.revoked_at = utcnow()
        session.add(
            AuditLog(
                id=new_id("aud"),
                actor_id=principal.user_id,
                actor_type="user",
                action="api_key_revoked",
                object_type="api_key",
                object_id=row.id,
                detail={"key_prefix": row.key_prefix},
                created_at=row.revoked_at,
            )
        )
        await session.commit()
