"""FastAPI dependency that authenticates a signed peer request (PROTOCOL §17.3).

The dependency order is deliberate: resolve the peer (``peer_unknown``), refuse a blocked
peer, resolve the key (``signature_unknown_key``), check the clock, verify the signature,
and only then consume the nonce. A Redis outage is a hard ``503``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, FederationPeer, FederationPeerKey
from app.db.session import get_session
from app.services.federation.nonces import NonceStoreUnavailable
from app.services.federation.peers import FederationFetchError, verify_peer
from app.services.federation.signature import (
    NONCE_TTL_SECONDS,
    authority_for_url,
    parse_signature_headers,
    verify_request_signature,
)


@dataclass(frozen=True)
class PeerPrincipal:
    peer: FederationPeer
    key: FederationPeerKey


def require_serve(principal: PeerPrincipal) -> None:
    if not principal.peer.serve:
        raise AppError(
            403,
            "export_disabled",
            "This peer may not sync from this instance.",
        )


async def require_signed_peer(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PeerPrincipal:
    settings = request.app.state.settings
    parsed = parse_signature_headers(request)
    peer = (
        await session.execute(
            select(FederationPeer).where(FederationPeer.instance_id == parsed.instance_id)
        )
    ).scalar_one_or_none()
    if peer is None:
        raise AppError(401, "peer_unknown", "The signing peer is not registered.")
    if peer.status == "blocked":
        raise AppError(403, "peer_blocked", "The signing peer is blocked.")
    key = (
        await session.execute(
            select(FederationPeerKey).where(
                FederationPeerKey.peer_id == peer.id,
                FederationPeerKey.kid == parsed.kid,
            )
        )
    ).scalar_one_or_none()
    if key is None:
        # A peer may have rotated its key since we last read its instance document. A
        # published key we do not know is the one case where re-reading is safe; the
        # existing key set must remain a valid rotation or the peer is blocked.
        key = await _refresh_peer_key(request, session, peer, parsed.kid)
    if key is None or (
        key.retired_at is not None
        and key.retired_at <= datetime.fromtimestamp(parsed.created, tz=UTC)
    ):
        raise AppError(401, "signature_unknown_key", "The signing key is not published.")
    verify_request_signature(
        request,
        public_key_b64=key.public_key,
        expected_authority=authority_for_url(settings.public_base_url),
        parsed=parsed,
    )
    store = getattr(request.app.state, "federation_nonces", None)
    if store is None:
        raise AppError(503, "federation_unavailable", "Replay protection is not configured.")
    try:
        fresh = await store.remember(f"{peer.instance_id}:{parsed.nonce}", NONCE_TTL_SECONDS)
    except NonceStoreUnavailable as exc:
        raise AppError(503, "federation_unavailable", "Replay protection is unavailable.") from exc
    if not fresh:
        raise AppError(401, "signature_replay", "The signature nonce was already used.")
    limiter = getattr(request.app.state, "federation_rate_limiter", None)
    if limiter is not None:
        allowed, retry_after = await limiter.hit(
            peer.instance_id, settings.federation_rate_limit_per_minute, 60
        )
        if not allowed:
            raise AppError(
                429,
                "rate_limited",
                "The peer exceeded the request limit.",
                headers={"Retry-After": str(retry_after)},
            )
    return PeerPrincipal(peer=peer, key=key)


async def _refresh_peer_key(
    request: Request,
    session: AsyncSession,
    peer: FederationPeer,
    kid: str,
) -> FederationPeerKey | None:
    """Re-read a peer's keys once for an unknown kid; return the key if it is published."""
    settings = request.app.state.settings
    try:
        unchanged = await verify_peer(
            session,
            peer=peer,
            settings=settings,
            transport=getattr(request.app.state, "federation_transport", None),
            actor_id=None,
        )
    except (FederationFetchError, AppError):
        return None
    if not unchanged:
        # ``verify_peer`` blocked the peer and wrote the audit row into this request's
        # session. The request now fails, and the session dependency does not commit on an
        # error, so the block must be committed here or the rolled-back session would
        # leave the peer active (finding FED-5).
        await session.commit()
        raise AppError(403, "peer_blocked", "The peer's identity changed and it is blocked.")
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=None,
            actor_type="peer",
            action="federation_peer_keys_refreshed",
            object_type="federation_peer",
            object_id=peer.id,
            detail={"requested_kid": kid},
            created_at=utcnow(),
        )
    )
    await session.commit()
    return (
        await session.execute(
            select(FederationPeerKey).where(
                FederationPeerKey.peer_id == peer.id,
                FederationPeerKey.kid == kid,
            )
        )
    ).scalar_one_or_none()
