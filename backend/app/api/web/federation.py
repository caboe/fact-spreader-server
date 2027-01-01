"""Peer management API (PROTOCOL §17.5).

Registration, keys, direction flags and deletion need ``federation:manage``. ``trust_cap``
and ``approval_mode`` are editorial policy and may also be set by ``documents:review``.
Every change is audited with the acting user; sessions are CSRF-protected by the auth layer.
"""

from __future__ import annotations

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import (
    FederationKeyRotation,
    FederationPeerCreate,
    FederationPeerInfo,
    FederationPeerKeyInfo,
    FederationPeerList,
    FederationPeerUpdate,
    FederationSyncAccepted,
)
from app.core.errors import AppError
from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, FederationPeer, FederationPeerKey, InstanceSigningKey
from app.db.session import get_session
from app.services.auth import Principal, require_any_permission, require_permission
from app.services.federation.identity import fingerprint, rotate_instance_key
from app.services.federation.peers import (
    FederationFetchError,
    peer_keys,
    peer_to_api,
    register_peer,
    verify_peer,
)
from app.services.federation.sync import enqueue_sync
from app.services.four_eyes import effective_four_eyes

router = APIRouter(prefix="/api/federation", tags=["federation"])
Manager = Annotated[Principal, Depends(require_permission("federation:manage"))]
FederationAccess = Annotated[
    Principal,
    Depends(require_any_permission("federation:manage", "documents:review")),
]

MANAGER_FIELDS = ("pull", "serve")


async def _peer(session: AsyncSession, peer_id: str) -> FederationPeer:
    peer = await session.get(FederationPeer, peer_id)
    if peer is None:
        raise AppError(404, "not_found", "The peer does not exist.")
    return peer


def _transport(request: Request) -> httpx.AsyncBaseTransport | None:
    transport = getattr(request.app.state, "federation_transport", None)
    return transport if isinstance(transport, httpx.AsyncBaseTransport) else None


def _key_info(row: InstanceSigningKey) -> FederationPeerKeyInfo:
    return FederationPeerKeyInfo(
        kid=row.kid,
        public_key=row.public_key,
        fingerprint=fingerprint(row.public_key),
        created_at=row.created_at,
        retired_at=row.retired_at,
    )


@router.get("/keys", response_model=list[FederationPeerKeyInfo])
async def list_instance_keys(
    _principal: Manager,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[FederationPeerKeyInfo]:
    rows = (
        (await session.execute(select(InstanceSigningKey).order_by(InstanceSigningKey.created_at)))
        .scalars()
        .all()
    )
    return [_key_info(row) for row in rows]


@router.post("/keys/rotate", response_model=FederationKeyRotation)
async def rotate_key(
    request: Request,
    principal: Manager,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> FederationKeyRotation:
    settings = request.app.state.settings
    new_key, previous = await rotate_instance_key(session, settings)
    await session.flush()
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="federation_key_rotated",
            object_type="instance",
            object_id=None,
            detail={
                "new_kid": new_key.kid,
                "previous_kid": previous.kid if previous is not None else None,
                "previous_retired_at": (
                    previous.retired_at.isoformat()
                    if previous is not None and previous.retired_at is not None
                    else None
                ),
            },
            created_at=utcnow(),
        )
    )
    await session.commit()
    return FederationKeyRotation(
        new_key=_key_info(new_key),
        previous_retired_at=previous.retired_at if previous is not None else None,
    )


@router.get("/peers", response_model=FederationPeerList)
async def list_peers(
    request: Request,
    _principal: FederationAccess,
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> FederationPeerList:
    settings = request.app.state.settings
    four_eyes = await effective_four_eyes(session, settings)
    total = (await session.execute(select(func.count(FederationPeer.id)))).scalar_one()
    peers = list(
        (
            await session.execute(
                select(FederationPeer)
                .order_by(FederationPeer.created_at)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    keys_by_peer: dict[str, list[FederationPeerKey]] = {peer.id: [] for peer in peers}
    if keys_by_peer:
        rows = (
            (
                await session.execute(
                    select(FederationPeerKey)
                    .where(FederationPeerKey.peer_id.in_(list(keys_by_peer)))
                    .order_by(FederationPeerKey.created_at)
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            keys_by_peer[row.peer_id].append(row)
    return FederationPeerList(
        data=[
            peer_to_api(
                peer,
                keys_by_peer[peer.id],
                settings=settings,
                auto_suspended=four_eyes.enabled and peer.approval_mode == "auto",
            )
            for peer in peers
        ],
        total=int(total),
    )


@router.post("/peers", status_code=201, response_model=FederationPeerInfo)
async def create_peer(
    body: FederationPeerCreate,
    request: Request,
    principal: Manager,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> FederationPeerInfo:
    settings = request.app.state.settings
    if body.approval_mode == "auto":
        four_eyes = await effective_four_eyes(session, settings)
        if four_eyes.enabled:
            raise AppError(
                409,
                "four_eyes_required",
                "Adoption cannot be enabled while four-eyes approval is on.",
            )
    try:
        peer = await register_peer(
            session,
            settings=settings,
            transport=_transport(request),
            actor_id=principal.user_id,
            base_url=body.base_url,
            trust_cap=body.trust_cap,
            approval_mode=body.approval_mode,
            pull=body.pull,
            serve=body.serve,
            expected_fingerprint=body.expected_fingerprint,
        )
    except FederationFetchError as exc:
        raise AppError(502 if exc.retryable else 422, exc.code, exc.detail) from exc
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="federation_peer_registered",
            object_type="federation_peer",
            object_id=peer.id,
            detail={
                "base_url": peer.base_url,
                "instance_id": peer.instance_id,
                "trust_cap": peer.trust_cap,
                "approval_mode": peer.approval_mode,
                "pull": peer.pull,
                "serve": peer.serve,
            },
            created_at=utcnow(),
        )
    )
    await session.commit()
    keys = await peer_keys(session, peer.id)
    four_eyes = await effective_four_eyes(session, settings)
    return peer_to_api(
        peer,
        keys,
        settings=settings,
        auto_suspended=four_eyes.enabled and peer.approval_mode == "auto",
    )


@router.patch("/peers/{peer_id}", response_model=FederationPeerInfo)
async def update_peer(
    peer_id: str,
    body: FederationPeerUpdate,
    request: Request,
    principal: FederationAccess,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> FederationPeerInfo:
    settings = request.app.state.settings
    peer = await _peer(session, peer_id)
    changes = {
        name: getattr(body, name)
        for name in ("trust_cap", "approval_mode", "pull", "serve")
        if getattr(body, name) is not None
    }
    if not changes:
        raise AppError(422, "empty_update", "The request changes no peer setting.")
    manager_only = [name for name in MANAGER_FIELDS if name in changes]
    if manager_only and not principal.has("federation:manage"):
        raise AppError(
            403,
            "permission_denied",
            "Only federation:manage may change the direction flags.",
        )
    if ("trust_cap" in changes or "approval_mode" in changes) and not body.note:
        raise AppError(
            422,
            "note_required",
            "A policy change needs a note explaining it.",
        )
    if changes.get("approval_mode") == "auto":
        four_eyes = await effective_four_eyes(session, settings)
        if four_eyes.enabled:
            raise AppError(
                409,
                "four_eyes_required",
                "Adoption cannot be enabled while four-eyes approval is on.",
            )
    previous = {name: getattr(peer, name) for name in changes}
    for name, value in changes.items():
        setattr(peer, name, value)
    if "approval_mode" in changes and changes["approval_mode"] != previous["approval_mode"]:
        peer.approval_mode_by = principal.user_id
        peer.approval_mode_at = utcnow()
    peer.updated_at = utcnow()
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="federation_peer_updated",
            object_type="federation_peer",
            object_id=peer.id,
            detail={"previous": previous, "changes": changes, "note": body.note},
            created_at=utcnow(),
        )
    )
    await session.commit()
    keys = await peer_keys(session, peer.id)
    four_eyes = await effective_four_eyes(session, settings)
    return peer_to_api(
        peer,
        keys,
        settings=settings,
        auto_suspended=four_eyes.enabled and peer.approval_mode == "auto",
    )


@router.post("/peers/{peer_id}/verify", response_model=FederationPeerInfo)
async def verify_peer_endpoint(
    peer_id: str,
    request: Request,
    principal: Manager,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> FederationPeerInfo:
    settings = request.app.state.settings
    peer = await _peer(session, peer_id)
    try:
        unchanged = await verify_peer(
            session,
            peer=peer,
            settings=settings,
            transport=_transport(request),
            actor_id=principal.user_id,
        )
    except FederationFetchError as exc:
        raise AppError(502 if exc.retryable else 422, exc.code, exc.detail) from exc
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="federation_peer_verified",
            object_type="federation_peer",
            object_id=peer.id,
            detail={"unchanged": unchanged, "status": peer.status},
            created_at=utcnow(),
        )
    )
    await session.commit()
    keys = await peer_keys(session, peer.id)
    four_eyes = await effective_four_eyes(session, settings)
    return peer_to_api(
        peer,
        keys,
        settings=settings,
        auto_suspended=four_eyes.enabled and peer.approval_mode == "auto",
    )


@router.post("/peers/{peer_id}/sync", status_code=202, response_model=FederationSyncAccepted)
async def sync_peer(
    peer_id: str,
    request: Request,
    principal: Manager,
    session: Annotated[AsyncSession, Depends(get_session)],
    include_interpretations: bool = Query(default=False),
) -> FederationSyncAccepted:
    """Enqueue an immediate pull. ``include_interpretations`` applies to this run only."""
    peer = await _peer(session, peer_id)
    if not peer.pull:
        raise AppError(
            409,
            "pull_disabled",
            "The peer is not registered for pulling; enable the pull flag first.",
        )
    if peer.status == "blocked":
        raise AppError(409, "peer_blocked", "A blocked peer cannot be synced.")
    job = await enqueue_sync(
        session,
        peer=peer,
        user_id=principal.user_id,
        include_interpretations=include_interpretations,
    )
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="federation_sync_requested",
            object_type="federation_peer",
            object_id=peer.id,
            detail={
                "job_id": job.id,
                "job_state": job.state,
                "include_interpretations": include_interpretations,
            },
            created_at=utcnow(),
        )
    )
    await session.commit()
    return FederationSyncAccepted(job_id=job.id, state=job.state, coalesced=job.state != "queued")


@router.delete("/peers/{peer_id}", status_code=204)
async def delete_peer(
    peer_id: str,
    request: Request,
    principal: Manager,
    session: Annotated[AsyncSession, Depends(get_session)],
    reason: str = Query(min_length=1, max_length=500),
) -> None:
    peer = await _peer(session, peer_id)
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="federation_peer_deleted",
            object_type="federation_peer",
            object_id=peer.id,
            detail={
                "reason": reason,
                "base_url": peer.base_url,
                "instance_id": peer.instance_id,
            },
            created_at=utcnow(),
        )
    )
    await session.delete(peer)
    await session.commit()
