"""Peer registration and identity verification (PROTOCOL §17.2, §17.5).

Registration is trust on first use: fetch the peer's instance document, verify the protocol
major and, when the operator supplies one, the fingerprint of the newest active key. A later
``POST /verify`` re-reads the document; an unexpected instance id or the disappearance of an
active key blocks the peer and never unblocks it automatically.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import FederationPeerInfo, FederationPeerKeyInfo
from app.core.config import Settings
from app.core.errors import AppError
from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, Document, FederationPeer, FederationPeerKey, Instance
from app.services.federation import FEDERATION_PROTOCOL_MAJOR
from app.services.federation.cursor import cursor_position
from app.services.federation.identity import fingerprint, public_key_bytes
from app.services.federation.net import prepare_target

# ``new_id("inst")`` is ``inst_`` followed by a 26-character Crockford base32 ULID
# (PROTOCOL §1). Anchoring the pattern rejects empty, oversized and control-character ids
# and the ``(origin_instance_id, origin_document_id)`` key can never collide with a
# ``doc_`` document id.
INSTANCE_ID_PATTERN = re.compile(r"inst_[0-9A-HJKMNP-TV-Z]{26}")


@dataclass(frozen=True)
class PublishedKey:
    kid: str
    public_key: str
    fingerprint: str
    created_at: datetime
    retired_at: datetime | None


@dataclass(frozen=True)
class InstanceDocument:
    instance_id: str
    name: str
    protocol_version: str
    keys: list[PublishedKey]
    raw: dict[str, Any]

    @property
    def newest_active_key(self) -> PublishedKey:
        active = [key for key in self.keys if key.retired_at is None]
        if not active:
            raise AppError(
                422,
                "unsupported_version",
                "The peer publishes no active federation key.",
            )
        return max(active, key=lambda key: key.created_at)


class FederationFetchError(Exception):
    """The peer could not be reached or answered something unusable."""

    def __init__(self, code: str, detail: str, *, retryable: bool = True) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.retryable = retryable


def normalize_base_url(base_url: str, settings: Settings) -> str:
    """Validate and canonicalise a peer base URL. Only an origin is accepted."""
    parsed = urlsplit(base_url.strip())
    if parsed.username or parsed.password:
        raise AppError(422, "invalid_base_url", "A base URL must not carry credentials.")
    if parsed.scheme not in {"http", "https"}:
        raise AppError(422, "invalid_base_url", "A base URL must use https.")
    if parsed.scheme == "http" and not settings.allows_insecure_http:
        raise AppError(
            422,
            "invalid_base_url",
            "A federation base URL must use https; plain http is test-only.",
        )
    if not parsed.hostname:
        raise AppError(422, "invalid_base_url", "A base URL needs a host.")
    if parsed.query or parsed.fragment:
        raise AppError(422, "invalid_base_url", "A base URL must not carry a query or fragment.")
    path = parsed.path.rstrip("/")
    if path:
        raise AppError(422, "invalid_base_url", "A base URL must be an origin without a path.")
    host = parsed.hostname.lower()
    if ":" in host:  # IPv6 literal: the URL needs brackets
        host = f"[{host}]"
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{host}{port}"


def validate_instance_id(instance_id: str) -> str:
    """Enforce the generated ``inst_<ULID>`` shape on a claimed instance id (PROTOCOL §1)."""
    if not isinstance(instance_id, str) or not INSTANCE_ID_PATTERN.fullmatch(instance_id):
        raise AppError(
            422,
            "invalid_instance_id",
            "The peer's instance id is not a valid instance id.",
        )
    return instance_id


def ensure_foreign_instance_id(instance_id: str, own_instance_id: str | None) -> None:
    """Refuse a peer that claims this instance's own identity (finding H7).

    Local documents are findable by their ``(origin_instance_id, origin_document_id)``
    pair; a peer that claims our own instance id would otherwise be able to tombstone or
    overwrite them through the import path.
    """
    if own_instance_id is not None and instance_id == own_instance_id:
        raise AppError(
            409,
            "peer_identity_conflict",
            "The peer claims this instance's own instance id; the registration is refused.",
        )


def _parse_datetime(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise AppError(422, "unsupported_version", f"The peer's {field} is missing.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AppError(422, "unsupported_version", f"The peer's {field} is invalid.") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_instance_document(payload: dict[str, Any]) -> InstanceDocument:
    """Validate the subset of ``GET /v1/instance`` that federation depends on."""
    federation = payload.get("federation")
    if not isinstance(federation, dict):
        raise AppError(
            422,
            "unsupported_version",
            "The peer does not publish a federation block.",
        )
    protocol_version = str(federation.get("protocol_version") or "")
    if not protocol_version.startswith(FEDERATION_PROTOCOL_MAJOR):
        raise AppError(
            422,
            "unsupported_version",
            f"The peer speaks {protocol_version or 'an unknown protocol'}, not "
            f"{FEDERATION_PROTOCOL_MAJOR}.",
        )
    instance_id = payload.get("instance_id")
    if not isinstance(instance_id, str) or not instance_id:
        raise AppError(422, "invalid_instance_id", "The peer's instance id is missing.")
    validate_instance_id(instance_id)
    raw_keys = federation.get("keys")
    if not isinstance(raw_keys, list) or not raw_keys:
        raise AppError(422, "unsupported_version", "The peer publishes no federation keys.")
    keys: list[PublishedKey] = []
    seen_kids: set[str] = set()
    for item in raw_keys:
        if not isinstance(item, dict):
            raise AppError(422, "unsupported_version", "A published key is malformed.")
        kid = str(item.get("kid") or "")
        if not kid or kid in seen_kids:
            raise AppError(
                422,
                "unsupported_version",
                "The peer's key list has a missing or duplicate key id.",
            )
        seen_kids.add(kid)
        public_key = str(item.get("public_key") or "")
        if item.get("alg", "Ed25519") != "Ed25519":
            raise AppError(422, "unsupported_version", "Only Ed25519 keys are accepted.")
        try:
            public_key_bytes(public_key)
        except Exception as exc:
            raise AppError(
                422, "unsupported_version", "A published key is not a valid Ed25519 key."
            ) from exc
        retired_raw = item.get("retired_at")
        keys.append(
            PublishedKey(
                kid=kid,
                public_key=public_key,
                fingerprint=fingerprint(public_key),
                created_at=_parse_datetime(item.get("created_at"), "key created_at"),
                retired_at=_parse_datetime(retired_raw, "key retired_at") if retired_raw else None,
            )
        )
    return InstanceDocument(
        instance_id=instance_id,
        name=str(payload.get("name") or ""),
        protocol_version=protocol_version,
        keys=keys,
        raw=payload,
    )


async def fetch_instance_document(
    base_url: str,
    *,
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None = None,
) -> InstanceDocument:
    """Fetch and validate a peer's public instance document."""
    timeout = httpx.Timeout(settings.federation_request_timeout_seconds, connect=10.0, read=30.0)
    send_url, extra_headers, extensions = await prepare_target(
        f"{base_url}/v1/instance", settings=settings, transport=transport
    )
    try:
        async with httpx.AsyncClient(
            timeout=timeout, transport=transport, follow_redirects=False
        ) as client:
            response = await client.get(send_url, headers=extra_headers, extensions=extensions)
    except httpx.HTTPError as exc:
        raise FederationFetchError(
            "peer_unavailable", f"The peer could not be reached: {type(exc).__name__}"
        ) from exc
    if response.status_code != 200:
        raise FederationFetchError(
            "peer_unavailable",
            f"The peer's instance document answered {response.status_code}.",
            retryable=response.status_code >= 500,
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise FederationFetchError("peer_unavailable", "The peer's answer is not JSON.") from exc
    if not isinstance(payload, dict):
        raise FederationFetchError("peer_unavailable", "The peer's answer is not an object.")
    return parse_instance_document(payload)


async def register_peer(
    session: AsyncSession,
    *,
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    actor_id: str,
    base_url: str,
    trust_cap: str = "B",
    approval_mode: str = "review",
    pull: bool = False,
    serve: bool = False,
    expected_fingerprint: str | None = None,
) -> FederationPeer:
    normalized = normalize_base_url(base_url, settings)
    document = await fetch_instance_document(normalized, settings=settings, transport=transport)
    # Registration must never bind our own identity to a peer (finding H7): the importer
    # resolves an existing document by the pair below, and a claimed own id would expose
    # every local document to that peer.
    local_instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    ensure_foreign_instance_id(
        document.instance_id, local_instance.id if local_instance is not None else None
    )
    newest = document.newest_active_key
    if expected_fingerprint and expected_fingerprint.strip() != newest.fingerprint:
        raise AppError(
            409,
            "peer_fingerprint_mismatch",
            "The peer's key fingerprint does not match the expected value.",
        )

    by_url = (
        await session.execute(select(FederationPeer).where(FederationPeer.base_url == normalized))
    ).scalar_one_or_none()
    if by_url is not None:
        if by_url.instance_id == document.instance_id:
            raise AppError(409, "peer_exists", "That peer is already registered.")
        raise AppError(
            409,
            "peer_identity_changed",
            "A different instance is answering at that URL; the registration is refused.",
        )
    by_instance = (
        await session.execute(
            select(FederationPeer).where(FederationPeer.instance_id == document.instance_id)
        )
    ).scalar_one_or_none()
    if by_instance is not None:
        raise AppError(
            409,
            "peer_exists",
            "That instance is already registered under another URL.",
        )
    # Deleting a peer releases its row but not the documents it delivered. Registering a
    # different peer under the same instance id would let it withdraw or overwrite those
    # imported documents (finding H7), so the identity stays bound while they exist.
    previously_imported = (
        await session.execute(
            select(Document.id)
            .where(
                or_(
                    Document.via_instance_id == document.instance_id,
                    Document.origin_instance_id == document.instance_id,
                )
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if previously_imported is not None:
        raise AppError(
            409,
            "peer_identity_conflict",
            "Documents previously imported from that instance still exist; the instance "
            "id cannot be registered again.",
        )

    now = utcnow()
    peer = FederationPeer(
        id=new_id("peer"),
        base_url=normalized,
        instance_id=document.instance_id,
        name=document.name[:200],
        trust_cap=trust_cap,
        approval_mode=approval_mode,
        pull=pull,
        serve=serve,
        approval_mode_by=actor_id if approval_mode == "auto" else None,
        approval_mode_at=now if approval_mode == "auto" else None,
        status="active",
        consecutive_failures=0,
        created_by=actor_id,
        created_at=now,
        updated_at=now,
    )
    session.add(peer)
    await session.flush()
    for key in document.keys:
        session.add(
            FederationPeerKey(
                id=new_id("pkey"),
                peer_id=peer.id,
                kid=key.kid,
                public_key=key.public_key,
                fingerprint=key.fingerprint,
                created_at=key.created_at,
                retired_at=key.retired_at,
            )
        )
    await session.flush()
    return peer


async def peer_keys(session: AsyncSession, peer_id: str) -> list[FederationPeerKey]:
    return list(
        (
            await session.execute(
                select(FederationPeerKey)
                .where(FederationPeerKey.peer_id == peer_id)
                .order_by(FederationPeerKey.created_at)
            )
        )
        .scalars()
        .all()
    )


def block_peer(peer: FederationPeer, reason: str) -> None:
    peer.status = "blocked"
    peer.blocked_reason = reason[:80]
    peer.updated_at = utcnow()


def merge_retirement(current: datetime | None, published: datetime | None) -> datetime | None:
    """Return the key's retirement time, which is permanent once recorded (finding FED-5).

    A peer that publishes a previously retired key again without ``retired_at`` (or with
    an earlier one) must not revive it: the first retirement we recorded stands, so a
    stolen old private key cannot become usable again after a rotation.
    """
    if current is not None:
        return current
    return published


async def verify_peer(
    session: AsyncSession,
    *,
    peer: FederationPeer,
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    actor_id: str | None,
) -> bool:
    """Re-read the peer's identity. Returns False and blocks the peer on a change."""
    document = await fetch_instance_document(peer.base_url, settings=settings, transport=transport)
    if document.instance_id != peer.instance_id:
        block_peer(peer, "peer_identity_changed")
        session.add(
            AuditLog(
                id=new_id("aud"),
                actor_id=actor_id,
                actor_type="user",
                action="federation_peer_blocked",
                object_type="federation_peer",
                object_id=peer.id,
                detail={
                    "reason": "peer_identity_changed",
                    "expected_instance_id": peer.instance_id,
                    "seen_instance_id": document.instance_id,
                },
                created_at=utcnow(),
            )
        )
        await session.flush()
        return False

    stored = await peer_keys(session, peer.id)
    published = {key.kid: key for key in document.keys}
    # An active key may only disappear through a rotation entry; if it is absent entirely
    # the peer's identity is no longer the one that was registered.
    missing = [row.kid for row in stored if row.retired_at is None and row.kid not in published]
    if missing:
        block_peer(peer, "peer_identity_changed")
        session.add(
            AuditLog(
                id=new_id("aud"),
                actor_id=actor_id,
                actor_type="user",
                action="federation_peer_blocked",
                object_type="federation_peer",
                object_id=peer.id,
                detail={"reason": "peer_identity_changed", "missing_kids": missing},
                created_at=utcnow(),
            )
        )
        await session.flush()
        return False

    known = {row.kid: row for row in stored}
    for key in document.keys:
        row = known.get(key.kid)
        if row is None:
            session.add(
                FederationPeerKey(
                    id=new_id("pkey"),
                    peer_id=peer.id,
                    kid=key.kid,
                    public_key=key.public_key,
                    fingerprint=key.fingerprint,
                    created_at=key.created_at,
                    retired_at=key.retired_at,
                )
            )
        elif row.public_key != key.public_key:
            block_peer(peer, "peer_identity_changed")
            await session.flush()
            return False
        else:
            row.retired_at = merge_retirement(row.retired_at, key.retired_at)
    if document.name:
        peer.name = document.name[:200]
    peer.updated_at = utcnow()
    await session.flush()
    return True


def peer_to_api(
    peer: FederationPeer,
    keys: list[FederationPeerKey],
    *,
    settings: Settings,
    auto_suspended: bool = False,
) -> FederationPeerInfo:
    newest = next((key for key in reversed(keys) if key.retired_at is None), None)
    return FederationPeerInfo(
        id=peer.id,
        base_url=peer.base_url,
        instance_id=peer.instance_id,
        name=peer.name,
        status=peer.status,
        blocked_reason=peer.blocked_reason,
        trust_cap=peer.trust_cap,
        approval_mode=peer.approval_mode,
        approval_mode_by=peer.approval_mode_by,
        approval_mode_at=peer.approval_mode_at,
        auto_suspended=auto_suspended,
        pull=peer.pull,
        serve=peer.serve,
        fingerprint=newest.fingerprint if newest else None,
        keys=[
            FederationPeerKeyInfo(
                kid=key.kid,
                public_key=key.public_key,
                fingerprint=key.fingerprint,
                created_at=key.created_at,
                retired_at=key.retired_at,
            )
            for key in keys
        ],
        last_sync_at=peer.last_sync_at,
        cursor_position=cursor_position(
            settings, instance_id=peer.instance_id, cursor=peer.last_cursor
        ),
        consecutive_failures=peer.consecutive_failures,
        last_error=dict(peer.last_error) if peer.last_error else None,
        created_at=peer.created_at,
        updated_at=peer.updated_at,
    )
