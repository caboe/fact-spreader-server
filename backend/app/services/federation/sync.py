"""The ``federation_sync`` worker job: pull one peer's feed and import it (PROTOCOL §17.6).

Phase 1 imports ``metadata_only`` bundles into the local review queue. Content modes,
summaries and tombstones arrive in Phase 2; until then a bundle with text or a tombstone for
an imported document stops the run with a visible error instead of being skipped silently.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import DocumentWarning
from app.core.config import Settings
from app.core.errors import AppError
from app.core.ids import new_id, sha256_bytes, utcnow
from app.db.models import AuditLog, Document, FederationPeer, Instance
from app.db.models import Job as JobRow
from app.services.federation.client import FederationClient, FederationClientError
from app.services.federation.identity import active_instance_key, ensure_instance_key

logger = logging.getLogger(__name__)

SUPPORTED_CONTENT_MODES = frozenset({"metadata_only"})
GRADE_ORDER = {"A": 0, "B": 1, "C": 2, "D": 3}


class FederationSyncError(Exception):
    def __init__(self, code: str, detail: str, *, retryable: bool = False) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.retryable = retryable


def effective_grade(declared: str | None, trust_cap: str) -> tuple[str, dict[str, Any]]:
    """The worse of the peer's declared grade and the trust cap (PROTOCOL §17.6)."""
    declared_grade = (declared or "D").upper()
    if declared_grade not in GRADE_ORDER:
        declared_grade = "D"
    cap = trust_cap.upper() if trust_cap.upper() in GRADE_ORDER else "B"
    effective = declared_grade if GRADE_ORDER[declared_grade] >= GRADE_ORDER[cap] else cap
    return effective, {
        "source": "peer_declared",
        "declared_grade": declared_grade,
        "trust_cap": cap,
    }


def _parse_datetime(value: Any, fallback: datetime) -> datetime:
    if not isinstance(value, str):
        return fallback
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return fallback
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _warning_list(items: Any) -> list[DocumentWarning]:
    warnings: list[DocumentWarning] = []
    for item in items or []:
        if isinstance(item, dict) and item.get("code"):
            warnings.append(
                DocumentWarning(code=str(item["code"]), message=str(item.get("message") or ""))
            )
    return warnings


async def _local_document(
    session: AsyncSession, *, peer: FederationPeer, origin_document_id: str
) -> Document | None:
    return (
        await session.execute(
            select(Document).where(
                Document.origin_instance_id == peer.instance_id,
                Document.origin_document_id == origin_document_id,
            )
        )
    ).scalar_one_or_none()


async def _apply_change(
    session: AsyncSession,
    *,
    peer: FederationPeer,
    client: FederationClient,
    change: dict[str, Any],
) -> bool:
    """Import one change. Returns True when a document row was created."""
    document_id = str(change.get("document_id") or "")
    version = int(change.get("version") or 0)
    if not document_id or version <= 0:
        raise FederationSyncError(
            "invalid_change", "The peer sent a change without a document id or version."
        )
    existing = await _local_document(session, peer=peer, origin_document_id=document_id)
    if change.get("deleted"):
        # A tombstone for a document that was never imported is a no-op. Withdrawing an
        # imported document through LightRAG is the Phase 2 path.
        if existing is None or existing.deleted:
            return False
        raise FederationSyncError(
            "document_withdrawn",
            "A withdrawal for an imported document needs the Phase 2 tombstone path.",
        )
    if existing is not None:
        # Same or older origin version: metadata may still change, but content does not.
        # Licence and redistribution propagation are Phase 2.
        if version <= int(existing.origin_version or 0):
            return False
        raise FederationSyncError(
            "federation_version_conflict",
            "A higher origin version for an imported document needs the Phase 2 path.",
        )

    bundle = await client.document(peer, document_id)
    content = bundle.get("content") or {}
    mode = str(content.get("mode") or "")
    if mode not in SUPPORTED_CONTENT_MODES:
        raise FederationSyncError(
            "unsupported_content_mode",
            f"The Phase 1 importer does not accept content mode {mode or 'missing'}.",
        )
    if content.get("markdown") is not None:
        raise FederationSyncError(
            "invalid_bundle", "A metadata-only bundle must not carry Markdown."
        )

    document_payload = bundle.get("document") or {}
    approval = bundle.get("approval") or {}
    if str(approval.get("instance_id") or "") != peer.instance_id:
        raise FederationSyncError(
            "invalid_bundle", "The bundle's approval does not belong to the peer."
        )
    declared = str(document_payload.get("source_quality") or "")
    grade, basis = effective_grade(declared, peer.trust_cap)
    basis["peer_instance_id"] = peer.instance_id

    now = utcnow()
    warnings = _warning_list(bundle.get("warnings"))
    warnings.append(
        DocumentWarning(
            code="federation_no_content",
            message=("The peer shares metadata only; there is no text to approve or index."),
        )
    )
    redistribution = str(document_payload.get("redistribution") or "metadata_only")
    if redistribution not in {"metadata_only", "excerpts_only", "full_text"}:
        redistribution = "metadata_only"
    peer_approved_at = _parse_datetime(approval.get("approved_at"), now)
    local = Document(
        id=new_id("doc"),
        title=str(document_payload.get("title") or "Untitled document")[:500],
        publisher=str(document_payload.get("publisher") or "Unknown")[:300],
        authors=[str(item) for item in (document_payload.get("authors") or [])][:100],
        publication_date=(
            datetime.fromisoformat(str(document_payload["publication_date"])).date()
            if document_payload.get("publication_date")
            else None
        ),
        url=(str(document_payload["url"]) if document_payload.get("url") else None),
        doi=(str(document_payload["doi"]) if document_payload.get("doi") else None),
        dataset_id=(
            str(document_payload["dataset_id"]) if document_payload.get("dataset_id") else None
        ),
        source_quality=grade,
        source_quality_basis=basis,
        domain_tags=[str(item) for item in (document_payload.get("domain_tags") or [])],
        language=str(document_payload.get("language") or "en")[:16],
        license=(str(document_payload["license"]) if document_payload.get("license") else None),
        redistribution=redistribution,
        origin_instance_id=peer.instance_id,
        origin_document_id=document_id,
        origin_version=version,
        via_instance_id=peer.instance_id,
        approval_method=str(approval.get("method") or "editor"),
        peer_approved_at=peer_approved_at,
        peer_summary=(dict(bundle["summary"]) if isinstance(bundle.get("summary"), dict) else None),
        # A metadata-only document has no content to hash; this identifier keeps the
        # duplicate detector from matching it against a submitted document.
        content_hash=sha256_bytes(f"{peer.instance_id}:{document_id}:{version}".encode()),
        state="received",
        version=1,
        content_type=str(document_payload.get("content_type") or "text/markdown"),
        warnings=[item.model_dump(mode="json") for item in warnings],
        figures=[],
        deleted=False,
        created_at=now,
        updated_at=now,
    )
    session.add(local)
    await session.flush()
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=None,
            actor_type="peer",
            action="document_imported",
            object_type="document",
            object_id=local.id,
            detail={
                "peer_instance_id": peer.instance_id,
                "origin_document_id": document_id,
                "origin_version": version,
                "content_mode": mode,
                "source_quality": grade,
                "queued": True,
            },
            created_at=now,
        )
    )
    await session.flush()
    return True


async def run_federation_sync_job(
    session: AsyncSession,
    *,
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    job: JobRow,
) -> int:
    """Walk one peer's feed from the stored cursor. Returns the number of new documents."""
    peer_id = str((job.payload or {}).get("peer_id") or "")
    peer = await session.get(FederationPeer, peer_id)
    if peer is None:
        raise FederationSyncError("peer_unknown", "The peer of this job no longer exists.")
    if not peer.pull:
        return 0
    if peer.status == "blocked":
        raise FederationSyncError("peer_blocked", peer.blocked_reason or "The peer is blocked.")
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        raise FederationSyncError("setup_required", "The instance is not initialised.")
    key_row = await active_instance_key(session)
    if key_row is None:
        key_row = await ensure_instance_key(session, settings)
        await session.flush()
    client = FederationClient(
        settings=settings,
        instance_id=instance.id,
        key_row=key_row,
        transport=transport,
    )

    imported = 0
    try:
        while True:
            request_cursor = peer.last_cursor
            page = await client.changes(
                peer, cursor=request_cursor, limit=settings.federation_page_size
            )
            data = page.get("data")
            if not isinstance(data, list):
                raise FederationSyncError("invalid_change", "The change page has no data list.")
            for change in data:
                if isinstance(change, dict) and await _apply_change(
                    session, peer=peer, client=client, change=change
                ):
                    imported += 1
            next_cursor = page.get("next_cursor")
            # The cursor marks the position after the last imported row, including on the
            # page that catches up with the head; an empty page keeps the old position.
            peer.last_cursor = str(next_cursor) if next_cursor else request_cursor
            peer.last_sync_at = utcnow()
            peer.consecutive_failures = 0
            peer.last_error = None
            peer.updated_at = utcnow()
            await session.commit()
            if not page.get("has_more"):
                break
            if not next_cursor:
                raise FederationSyncError(
                    "invalid_change", "The change page claims more rows but has no cursor."
                )
    except (FederationClientError, FederationSyncError, AppError) as exc:
        await session.rollback()
        await _record_failure(session, peer_id=peer_id, error=exc)
        if isinstance(exc, FederationSyncError):
            raise
        if isinstance(exc, FederationClientError):
            raise FederationSyncError(exc.code, exc.detail, retryable=exc.retryable) from exc
        raise FederationSyncError(exc.code, exc.detail, retryable=False) from exc
    logger.info(
        "federation_sync_done",
        extra={"event": "federation", "peer_id": peer_id, "imported": imported},
    )
    return imported


async def _record_failure(session: AsyncSession, *, peer_id: str, error: Exception) -> None:
    peer = await session.get(FederationPeer, peer_id)
    if peer is None:
        return
    code = getattr(error, "code", "internal_error")
    detail = getattr(error, "detail", str(error))
    peer.consecutive_failures = int(peer.consecutive_failures or 0) + 1
    peer.last_error = {"code": str(code), "message": str(detail)[:500]}
    peer.updated_at = utcnow()
    await session.commit()


async def enqueue_sync(
    session: AsyncSession,
    *,
    peer: FederationPeer,
    user_id: str | None = None,
) -> JobRow:
    """Enqueue one sync job per peer; a running job coalesces the request."""
    existing = (
        await session.execute(
            select(JobRow)
            .where(
                JobRow.kind == "federation_sync",
                JobRow.state.in_(("queued", "running")),
                JobRow.payload["peer_id"].astext == peer.id,
            )
            .order_by(JobRow.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    job = JobRow(
        id=new_id("job"),
        kind="federation_sync",
        state="queued",
        payload={"peer_id": peer.id},
        progress=0.0,
        user_id=user_id,
        created_at=utcnow(),
    )
    session.add(job)
    await session.flush()
    return job


async def enqueue_due_syncs(session: AsyncSession, settings: Settings) -> int:
    """Queue a sync for every pull peer whose interval has elapsed."""
    if not settings.federation_enabled:
        return 0
    cutoff = utcnow() - timedelta(minutes=settings.federation_sync_interval_minutes)
    peers = list(
        (
            await session.execute(
                select(FederationPeer).where(
                    FederationPeer.pull.is_(True),
                    FederationPeer.status == "active",
                    (
                        (FederationPeer.last_sync_at.is_(None))
                        | (FederationPeer.last_sync_at < cutoff)
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    queued = 0
    for peer in peers:
        job = await enqueue_sync(session, peer=peer)
        if job.state == "queued":
            queued += 1
    return queued
