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
from app.db.models import FederationPeer, FederationPeerKey
from app.db.session import get_session
from app.services.federation.nonces import NonceStoreUnavailable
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
    return PeerPrincipal(peer=peer, key=key)
