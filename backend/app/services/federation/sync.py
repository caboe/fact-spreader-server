"""The ``federation_sync`` worker job: pull one peer's feed and import it (PROTOCOL §17.6).

The importer is idempotent and resumable: it walks from the stored cursor, verifies every
content hash before it stores a byte, and only advances the cursor after a page is fully
applied. Imported text is untrusted data like a local submission, and it never enters
LightRAG without a local approval (or an explicit per-peer policy, Phase 3).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import DocumentWarning, PeerSummary
from app.contracts.enums import DocumentRole
from app.core.config import Settings
from app.core.errors import AppError
from app.core.ids import new_id, sha256_bytes, sha256_text, utcnow
from app.db.models import AuditLog, Document, DocumentVersion, FederationPeer, Instance
from app.db.models import Job as JobRow
from app.retrieval.lightrag import LightRAGClient
from app.services.documents import (
    injection_suspected,
    latest_version,
    update_corpus_version,
    withdraw_document_record,
)
from app.services.federation.client import FederationClient, FederationClientError
from app.services.federation.content import select_excerpt
from app.services.federation.identity import active_instance_key, ensure_instance_key
from app.services.four_eyes import effective_four_eyes
from app.services.gate_policy import effective_gate_min_quality, stricter
from app.services.methodology import Methodology
from app.services.publishers import PublisherRegistry, grade_at_least

logger = logging.getLogger(__name__)

CONTENT_MODES = frozenset({"metadata_only", "excerpt", "full_text"})
GRADE_ORDER = {"A": 0, "B": 1, "C": 2, "D": 3}
# Adoption (approval_mode = auto) keeps its own floor of B: lowering the gate expresses
# trust in documents an editor approved here, not in documents nobody on this instance
# reviewed (PROTOCOL §17.6, D145). The effective floor is the stricter of B and the gate.
ADOPTION_MIN_QUALITY = "B"
REDISTRIBUTION_ORDER = {"metadata_only": 0, "excerpts_only": 1, "full_text": 2}
CORPUS_STATES = frozenset({"approved", "indexing", "indexed"})
# A local editorial decision that peer adoption must never overrule (finding FED-9).
LOCAL_REFUSED_STATES = frozenset({"rejected", "withdrawn"})
# The origin document id is stored in a ``String(64)`` column (PROTOCOL §1 says ids are
# opaque prefixed ULIDs). A peer id that cannot fit is a document failure, not a sync
# failure; a length/charset bound keeps the column safe without rejecting a peer that uses
# another printable id shape (finding FED-12).
MAX_ORIGIN_DOCUMENT_ID = 64
ORIGIN_DOCUMENT_ID_PATTERN = re.compile(r"[A-Za-z0-9._:-]{1,64}")
MAX_DB_INTEGER = 2**31 - 1
MAX_SUMMARY_CHARS = 2000
MAX_WARNING_CHARS = 1000


class FederationSyncError(Exception):
    def __init__(self, code: str, detail: str, *, retryable: bool = False) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.retryable = retryable


@dataclass
class SyncContext:
    session: AsyncSession
    peer: FederationPeer
    client: FederationClient
    settings: Settings
    lightrag: LightRAGClient | None
    publishers: PublisherRegistry
    methodology: Methodology
    include_interpretations: bool = False


@dataclass(frozen=True)
class IncomingContent:
    mode: str
    markdown: str | None
    sha256: str | None
    warnings: list[DocumentWarning]
    error: DocumentWarning | None = None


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


def _valid_redistribution(value: Any) -> str | None:
    return str(value) if value in REDISTRIBUTION_ORDER else None


def narrower(*values: str | None) -> str:
    """The narrowest of the received, stored and local-cap values; never widens."""
    candidates = [value for value in values if value in REDISTRIBUTION_ORDER]
    if not candidates:
        return "metadata_only"
    return min(candidates, key=lambda value: REDISTRIBUTION_ORDER[value])


def _apply_change_metadata(document: Document, change: dict[str, Any], settings: Settings) -> None:
    """Licence and a narrowing redistribution travel on the change row itself."""
    document.redistribution = narrower(
        document.redistribution,
        _valid_redistribution(change.get("redistribution")),
        settings.federation_max_import_redistribution,
    )
    if "license" in change:
        document.license = change.get("license")
    if "document_role" in change:
        document.document_role = _valid_document_role(change.get("document_role"))


def _parse_datetime(value: Any, fallback: datetime) -> datetime:
    if not isinstance(value, str):
        return fallback
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return fallback
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _warning_list(items: Any) -> list[DocumentWarning]:
    warnings: list[DocumentWarning] = []
    for item in items or []:
        if isinstance(item, dict) and item.get("code"):
            warnings.append(
                DocumentWarning(
                    code=str(item["code"])[:80],
                    message=str(item.get("message") or "")[:MAX_WARNING_CHARS],
                )
            )
    return warnings


def _origin_document_id(value: Any) -> str | None:
    """Return a peer document id that fits the local column and safe characters, else None."""
    if not isinstance(value, str) or len(value) > MAX_ORIGIN_DOCUMENT_ID:
        return None
    return value if ORIGIN_DOCUMENT_ID_PATTERN.fullmatch(value) else None


def _change_version(value: Any) -> int | None:
    """Return a version that both the protocol and the database integer column accept."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 1 <= value <= MAX_DB_INTEGER else None


def _safe_peer_summary(value: Any) -> dict[str, Any] | None:
    """Validate a peer summary before it is stored (finding FED-12).

    The summary reaches the editorial queue as a schema-validated object; an unreadable
    or oversized shape is dropped and the editors see the document without a summary, so
    one malformed bundle can never break ``GET /v1/review/queue``.
    """
    if not isinstance(value, dict):
        return None
    try:
        summary = PeerSummary.model_validate(value)
    except ValidationError:
        return None
    if len(summary.text) > MAX_SUMMARY_CHARS:
        return None
    return summary.model_dump(mode="json")


def _warning_codes(document: Document) -> set[str]:
    return {
        str(item.get("code"))
        for item in (document.warnings or [])
        if isinstance(item, dict) and item.get("code")
    }


def _append_warning(document: Document, warning: DocumentWarning) -> None:
    warnings = [dict(item) for item in (document.warnings or []) if isinstance(item, dict)]
    if not any(item.get("code") == warning.code for item in warnings):
        warnings.append(warning.model_dump(mode="json"))
    document.warnings = warnings


def _approval(bundle: dict[str, Any]) -> dict[str, Any]:
    approval = bundle.get("approval")
    return approval if isinstance(approval, dict) else {}


def _prepare_content(
    change: dict[str, Any], bundle: dict[str, Any], settings: Settings
) -> IncomingContent:
    content = bundle.get("content")
    if not isinstance(content, dict):
        return IncomingContent(
            mode="metadata_only",
            markdown=None,
            sha256=None,
            warnings=[],
            error=DocumentWarning(
                code="federation_content_mismatch",
                message="The bundle has no content block.",
            ),
        )
    mode = str(content.get("mode") or "")
    warnings = _warning_list(bundle.get("warnings"))
    if mode not in CONTENT_MODES:
        return IncomingContent(
            mode="metadata_only",
            markdown=None,
            sha256=None,
            warnings=warnings,
            error=DocumentWarning(
                code="federation_content_mismatch",
                message=f"The bundle uses an unknown content mode {mode!r}.",
            ),
        )
    if mode == "metadata_only":
        if content.get("markdown") is not None:
            return IncomingContent(
                mode=mode,
                markdown=None,
                sha256=None,
                warnings=warnings,
                error=DocumentWarning(
                    code="federation_content_mismatch",
                    message="A metadata-only bundle must not carry Markdown.",
                ),
            )
        return IncomingContent(mode=mode, markdown=None, sha256=None, warnings=warnings)

    markdown = content.get("markdown")
    if not isinstance(markdown, str) or not markdown.strip():
        return IncomingContent(
            mode=mode,
            markdown=None,
            sha256=None,
            warnings=warnings,
            error=DocumentWarning(
                code="federation_content_mismatch",
                message="The bundle carries no readable Markdown.",
            ),
        )
    if len(markdown.encode("utf-8")) > settings.federation_max_document_bytes:
        return IncomingContent(
            mode=mode,
            markdown=None,
            sha256=None,
            warnings=warnings,
            error=DocumentWarning(
                code="federation_content_too_large",
                message="The bundle content is larger than the import cap.",
            ),
        )
    computed = sha256_text(markdown)
    if content.get("sha256") != computed:
        return IncomingContent(
            mode=mode,
            markdown=None,
            sha256=None,
            warnings=warnings,
            error=DocumentWarning(
                code="federation_content_mismatch",
                message="The content hash does not match the received Markdown.",
            ),
        )
    payload = bundle.get("document") or {}
    if mode == "full_text" and payload.get("content_hash") != computed:
        return IncomingContent(
            mode=mode,
            markdown=None,
            sha256=None,
            warnings=warnings,
            error=DocumentWarning(
                code="federation_content_mismatch",
                message="The full-text hash does not match the origin content hash.",
            ),
        )
    return IncomingContent(mode=mode, markdown=markdown, sha256=computed, warnings=warnings)


def _safe_import_url(value: Any) -> str | None:
    """Drop a peer URL that is not an absolute http(s) URL (finding M13)."""
    if not value:
        return None
    from app.core.urls import safe_http_url

    try:
        return safe_http_url(str(value))
    except ValueError:
        return None


def _valid_document_role(value: Any) -> str:
    try:
        return DocumentRole(str(value)).value
    except ValueError:
        return DocumentRole.EVIDENCE.value


def _payload_fields(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": str(payload.get("title") or "Untitled document")[:500],
        "publisher": str(payload.get("publisher") or "Unknown")[:300],
        "authors": [str(item) for item in (payload.get("authors") or [])][:100],
        "publication_date": _parse_date(payload.get("publication_date")),
        "url": _safe_import_url(payload.get("url")),
        "doi": str(payload["doi"]) if payload.get("doi") else None,
        "dataset_id": str(payload["dataset_id"]) if payload.get("dataset_id") else None,
        "domain_tags": [str(item) for item in (payload.get("domain_tags") or [])],
        "language": str(payload.get("language") or "en")[:16],
        "content_type": str(payload.get("content_type") or "text/markdown"),
        "document_role": _valid_document_role(payload.get("document_role")),
    }


def _stored_content(
    redistribution: str, content: IncomingContent
) -> tuple[str | None, str | None, bool]:
    """Apply the receiver's redistribution cap to the received content.

    Returns ``(markdown, sha256, narrowed)``. A metadata-only policy stores no text; an
    excerpts-only policy stores a deterministic excerpt of a full-text bundle.
    """
    if content.markdown is None or content.sha256 is None:
        return None, None, False
    if redistribution == "metadata_only":
        return None, None, True
    if redistribution == "excerpts_only" and content.mode == "full_text":
        excerpt = select_excerpt(content.markdown)
        return excerpt, sha256_text(excerpt), True
    return content.markdown, content.sha256, False


def _import_warnings(
    ctx: SyncContext,
    *,
    payload: dict[str, Any],
    content: IncomingContent,
    grade: str,
    has_content: bool,
    narrowed: bool,
) -> list[DocumentWarning]:
    warnings = list(content.warnings)
    if not has_content:
        warnings.append(
            DocumentWarning(
                code="federation_no_content",
                message="The peer shares metadata only; there is no text to approve or index.",
            )
        )
    if narrowed:
        warnings.append(
            DocumentWarning(
                code="federation_excerpt_fallback",
                message=(
                    "The local redistribution policy stores only an excerpt of this document."
                ),
            )
        )
    if content.markdown and injection_suspected(content.markdown):
        warnings.append(
            DocumentWarning(
                code="injection_suspected",
                message="The document contains text that looks like an instruction.",
            )
        )
    if content.markdown and payload.get("language") not in ctx.settings.supported_languages:
        warnings.append(
            DocumentWarning(
                code="unsupported_language",
                message=f"The document language {payload.get('language')!r} is not supported.",
            )
        )
    if not payload.get("license"):
        warnings.append(
            DocumentWarning(
                code="license_missing",
                message="No license is recorded; the editor must confirm the metadata.",
            )
        )
    if grade == "D":
        warnings.append(
            DocumentWarning(
                code="low_source_grade",
                message="The publisher resolves to source grade D.",
            )
        )
    return warnings


def _identity_hash(peer: FederationPeer, document_id: str, version: int) -> str:
    return sha256_bytes(f"{peer.instance_id}:{document_id}:{version}".encode())


async def _audit(
    session: AsyncSession, *, action: str, document_id: str, detail: dict[str, Any]
) -> None:
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=None,
            actor_type="peer",
            action=action,
            object_type="document",
            object_id=document_id,
            detail=detail,
            created_at=utcnow(),
        )
    )


async def _reject_change(ctx: SyncContext, change: Any, *, code: str) -> None:
    """Record a change row we cannot import and let the cursor move past it (FED-12).

    The audit row is keyed on the peer, not on the rejected value, because a malformed
    document id may not fit ``audit_log.object_id``; the detail keeps a bounded prefix for
    the operator to correlate with the peer's log.
    """
    payload = change if isinstance(change, dict) else {}
    session = ctx.session
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=None,
            actor_type="peer",
            action="federation_import_rejected",
            object_type="federation_peer",
            object_id=ctx.peer.id,
            detail={
                "code": code,
                "peer_instance_id": ctx.peer.instance_id,
                "document_id": str(payload.get("document_id"))[:200],
                "version": str(payload.get("version"))[:40],
            },
            created_at=utcnow(),
        )
    )


async def _local_document(
    session: AsyncSession, *, peer: FederationPeer, origin_document_id: str
) -> Document | None:
    """Find the document an imported change refers to.

    The ``via_instance_id`` predicate binds the lookup to the peer row's claimed identity
    and excludes every locally authored document (``via_instance_id`` is NULL there), so a
    peer can never tombstone or overwrite a local document by claiming its origin pair.
    """
    return (
        await session.execute(
            select(Document).where(
                Document.origin_instance_id == peer.instance_id,
                Document.via_instance_id == peer.instance_id,
                Document.origin_document_id == origin_document_id,
            )
        )
    ).scalar_one_or_none()


def _common_fields(
    ctx: SyncContext, change: dict[str, Any], bundle: dict[str, Any]
) -> dict[str, Any]:
    payload = bundle.get("document") or {}
    approval = _approval(bundle)
    declared = str(payload.get("source_quality") or "")
    grade, basis = effective_grade(declared, ctx.peer.trust_cap)
    basis["peer_instance_id"] = ctx.peer.instance_id
    redistribution = narrower(
        _valid_redistribution(payload.get("redistribution")),
        _valid_redistribution(change.get("redistribution")),
        ctx.settings.federation_max_import_redistribution,
    )
    return {
        **_payload_fields(payload),
        "source_quality": grade,
        "source_quality_basis": basis,
        "license": payload.get("license"),
        "redistribution": redistribution,
        "origin_instance_id": ctx.peer.instance_id,
        "origin_document_id": str(change.get("document_id")),
        "origin_version": int(change.get("version") or 0),
        "via_instance_id": ctx.peer.instance_id,
        "approval_method": str(approval.get("method") or "editor"),
        "peer_approved_at": _parse_datetime(approval.get("approved_at"), utcnow()),
        "peer_summary": _safe_peer_summary(bundle.get("summary")),
    }


async def _duplicate_of(
    session: AsyncSession, *, content_hash: str, exclude_id: str | None = None
) -> str | None:
    statement = select(Document.id).where(
        Document.content_hash == content_hash,
        Document.deleted.is_(False),
    )
    if exclude_id is not None:
        statement = statement.where(Document.id != exclude_id)
    return (
        await session.execute(statement.order_by(Document.created_at).limit(1))
    ).scalar_one_or_none()


async def _maybe_auto_approve(
    ctx: SyncContext,
    document: Document,
    *,
    has_content: bool,
    locally_refused: bool = False,
) -> None:
    """Apply the peer's explicit `auto` policy, or record why it did not apply (D106).

    Adoption is bounded by the editorial decisions that outrank a standing peer policy:
    four-eyes, a duplicate, a grade below the gate, a peer that was blocked mid-run, a
    document the editors already rejected or withdrew (finding FED-9) and a document that
    carries the injection flag (FED-11).
    """
    if not has_content or ctx.peer.approval_mode != "auto":
        return
    four_eyes = await effective_four_eyes(ctx.session, ctx.settings)
    current_status = (
        await ctx.session.execute(
            select(FederationPeer.status).where(FederationPeer.id == ctx.peer.id)
        )
    ).scalar_one_or_none()
    instance = (await ctx.session.execute(select(Instance).limit(1))).scalar_one_or_none()
    adoption_floor = stricter(ADOPTION_MIN_QUALITY, effective_gate_min_quality(instance))
    reason: str | None = None
    if four_eyes.enabled:
        reason = "four_eyes"
    elif current_status is None:
        reason = "peer_unknown"
    elif current_status != "active":
        reason = "peer_blocked"
    elif locally_refused:
        # A peer re-emitting an approved state may put a locally rejected or withdrawn
        # document back into the queue, but only an editor may re-approve it (FED-9).
        reason = "locally_rejected"
    elif document.state == "duplicate":
        reason = "duplicate"
    elif not grade_at_least(document.source_quality, adoption_floor):
        reason = "below_gate"
    elif "injection_suspected" in _warning_codes(document):
        # The import flags instruction-like text; a standing policy cannot overrule the
        # editorial check the flag exists for (FED-11).
        reason = "injection_suspected"
    elif ctx.peer.approval_mode_by is None:
        reason = "approver_missing"
    if reason is not None:
        detail = reason.replace("_", " ")
        if reason == "below_gate":
            detail = f"{detail} (minimum grade {adoption_floor})"
        _append_warning(
            document,
            DocumentWarning(
                code="federation_auto_refused",
                message=(
                    "Adoption did not apply to this document: "
                    f"{detail}. It stays in the review queue."
                ),
            ),
        )
        await _audit(
            ctx.session,
            action="federation_auto_refused",
            document_id=document.id,
            detail={
                "peer_instance_id": ctx.peer.instance_id,
                "reason": reason,
                "origin_version": document.origin_version,
            },
        )
        return
    now = utcnow()
    document.state = "approved"
    document.approval_method = "peer_adoption"
    document.approved_by = ctx.peer.approval_mode_by
    document.approved_at = now
    document.updated_at = now
    ctx.session.add(
        JobRow(
            id=new_id("job"),
            kind="document_index",
            state="queued",
            payload={"document_id": document.id, "version": document.version},
            progress=0.0,
            user_id=ctx.peer.approval_mode_by,
            created_at=now,
        )
    )
    await _audit(
        ctx.session,
        action="document_auto_approved",
        document_id=document.id,
        detail={
            "peer_instance_id": ctx.peer.instance_id,
            "approved_by": ctx.peer.approval_mode_by,
            "approval_method": "peer_adoption",
            "origin_version": document.origin_version,
            "source_quality": document.source_quality,
        },
    )


async def _new_document(
    ctx: SyncContext,
    *,
    change: dict[str, Any],
    bundle: dict[str, Any],
    content: IncomingContent,
) -> bool:
    now = utcnow()
    fields = _common_fields(ctx, change, bundle)
    grade = str(fields["source_quality"])
    markdown, content_hash, narrowed = _stored_content(str(fields["redistribution"]), content)
    duplicate_of = (
        await _duplicate_of(ctx.session, content_hash=content_hash)
        if markdown is not None and content_hash is not None
        else None
    )
    warnings = _import_warnings(
        ctx,
        payload=bundle.get("document") or {},
        content=content,
        grade=grade,
        has_content=markdown is not None,
        narrowed=narrowed and content.markdown is not None,
    )
    if duplicate_of:
        warnings.append(
            DocumentWarning(
                code="duplicate_suspected",
                message=f"A near-duplicate of {duplicate_of} exists.",
            )
        )
    document = Document(
        id=new_id("doc"),
        title=fields["title"],
        publisher=fields["publisher"],
        authors=fields["authors"],
        publication_date=fields["publication_date"],
        url=fields["url"],
        doi=fields["doi"],
        dataset_id=fields["dataset_id"],
        source_quality=grade,
        source_quality_basis=fields["source_quality_basis"],
        document_role=fields["document_role"],
        domain_tags=fields["domain_tags"],
        language=fields["language"],
        license=fields["license"],
        redistribution=fields["redistribution"],
        origin_instance_id=fields["origin_instance_id"],
        origin_document_id=fields["origin_document_id"],
        origin_version=fields["origin_version"],
        via_instance_id=fields["via_instance_id"],
        approval_method=fields["approval_method"],
        peer_approved_at=fields["peer_approved_at"],
        peer_summary=fields["peer_summary"],
        content_hash=content_hash
        or _identity_hash(ctx.peer, fields["origin_document_id"], fields["origin_version"]),
        state=("duplicate" if duplicate_of else ("ready" if markdown is not None else "received")),
        version=1,
        content_type=fields["content_type"],
        warnings=[warning.model_dump(mode="json") for warning in warnings],
        figures=[],
        duplicate_of=duplicate_of,
        deleted=False,
        created_at=now,
        updated_at=now,
    )
    ctx.session.add(document)
    if markdown is not None and content_hash is not None:
        ctx.session.add(
            DocumentVersion(
                id=new_id("ver"),
                document_id=document.id,
                version=1,
                content_hash=content_hash,
                content_md=markdown,
                size_bytes=len(markdown.encode("utf-8")),
                created_at=now,
            )
        )
    await ctx.session.flush()
    await _audit(
        ctx.session,
        action="document_imported",
        document_id=document.id,
        detail={
            "peer_instance_id": ctx.peer.instance_id,
            "origin_document_id": fields["origin_document_id"],
            "origin_version": fields["origin_version"],
            "content_mode": content.mode,
            "source_quality": grade,
            "queued": document.state not in {"approved", "duplicate"},
            "duplicate_of": duplicate_of,
        },
    )
    await _maybe_auto_approve(ctx, document, has_content=markdown is not None)
    return True


async def _failed_document(
    ctx: SyncContext,
    *,
    change: dict[str, Any],
    bundle: dict[str, Any],
    error: DocumentWarning,
) -> bool:
    now = utcnow()
    fields = _common_fields(ctx, change, bundle)
    document = Document(
        id=new_id("doc"),
        title=fields["title"],
        publisher=fields["publisher"],
        authors=fields["authors"],
        publication_date=fields["publication_date"],
        url=fields["url"],
        doi=fields["doi"],
        dataset_id=fields["dataset_id"],
        source_quality=fields["source_quality"],
        source_quality_basis=fields["source_quality_basis"],
        document_role=fields["document_role"],
        domain_tags=fields["domain_tags"],
        language=fields["language"],
        license=fields["license"],
        redistribution=fields["redistribution"],
        origin_instance_id=fields["origin_instance_id"],
        origin_document_id=fields["origin_document_id"],
        origin_version=fields["origin_version"],
        via_instance_id=fields["via_instance_id"],
        approval_method=fields["approval_method"],
        peer_approved_at=fields["peer_approved_at"],
        peer_summary=fields["peer_summary"],
        content_hash=_identity_hash(
            ctx.peer, fields["origin_document_id"], fields["origin_version"]
        ),
        state="failed",
        version=1,
        content_type=fields["content_type"],
        warnings=[error.model_dump(mode="json")],
        figures=[],
        deleted=False,
        created_at=now,
        updated_at=now,
    )
    ctx.session.add(document)
    await ctx.session.flush()
    await _audit(
        ctx.session,
        action="document_import_failed",
        document_id=document.id,
        detail={
            "peer_instance_id": ctx.peer.instance_id,
            "origin_document_id": fields["origin_document_id"],
            "origin_version": fields["origin_version"],
            "code": error.code,
        },
    )
    return False


def _copy_metadata(document: Document, fields: dict[str, Any]) -> None:
    for name in (
        "title",
        "publisher",
        "authors",
        "publication_date",
        "url",
        "doi",
        "dataset_id",
        "domain_tags",
        "language",
        "content_type",
        "document_role",
        "source_quality",
        "source_quality_basis",
        "license",
        "origin_version",
        "approval_method",
        "peer_approved_at",
        "peer_summary",
    ):
        setattr(document, name, fields[name])


async def _same_version(
    ctx: SyncContext,
    document: Document,
    *,
    change: dict[str, Any],
    bundle: dict[str, Any],
    content: IncomingContent,
    previous_redistribution: str,
) -> bool:
    now = utcnow()
    fields = _common_fields(ctx, change, bundle)
    document.peer_approved_at = fields["peer_approved_at"]
    document.peer_summary = fields["peer_summary"]
    document.approval_method = fields["approval_method"]
    document.updated_at = now
    if content.error is not None:
        _append_warning(document, content.error)
        return False
    stored_markdown, stored_hash, _narrowed = _stored_content(previous_redistribution, content)
    if (
        content.markdown is not None
        and stored_markdown is not None
        and document.content_hash != stored_hash
    ):
        _append_warning(
            document,
            DocumentWarning(
                code="federation_version_conflict",
                message=(
                    "The peer sent different content for the same origin version; the "
                    "local document was not overwritten."
                ),
            ),
        )
        return False
    if document.state in LOCAL_REFUSED_STATES and _change_restores_withdrawn(change, document):
        locally_refused = True
        document.state = "ready" if stored_markdown is not None else "received"
        document.approved_by = None
        document.approved_at = None
        document.notes = None
        await _audit(
            ctx.session,
            action="document_requeued",
            document_id=document.id,
            detail={
                "peer_instance_id": ctx.peer.instance_id,
                "origin_version": fields["origin_version"],
            },
        )
        await _maybe_auto_approve(
            ctx,
            document,
            has_content=stored_markdown is not None,
            locally_refused=locally_refused,
        )
    return False


async def _upgrade(
    ctx: SyncContext,
    document: Document,
    *,
    change: dict[str, Any],
    bundle: dict[str, Any],
    content: IncomingContent,
) -> bool:
    now = utcnow()
    fields = _common_fields(ctx, change, bundle)
    if content.error is not None:
        _append_warning(document, content.error)
        document.updated_at = now
        return False
    # A queued index job for the old version must not run against the new, unapproved
    # content (finding H6). The runtime version guard still fails it, but cancelling keeps
    # the window short.
    from app.services.documents import cancel_queued_index_jobs

    await cancel_queued_index_jobs(ctx.session, document.id, reason="document_upgraded")
    previous_state = document.state
    if previous_state in CORPUS_STATES:
        if ctx.lightrag is None:
            raise FederationSyncError(
                "index_removal_unavailable",
                "A new origin version needs the indexed content removed first.",
                retryable=True,
            )
        await ctx.lightrag.delete_by_file_source([f"{document.id}@v{document.version}"])
        instance = (await ctx.session.execute(select(Instance).limit(1))).scalar_one_or_none()
        if instance is not None:
            await update_corpus_version(ctx.session, instance)
    new_local_version = int(document.version) + 1
    _copy_metadata(document, fields)
    document.redistribution = narrower(document.redistribution, str(fields["redistribution"]))
    markdown, content_hash, narrowed = _stored_content(document.redistribution, content)
    warnings = [
        warning.model_dump(mode="json")
        for warning in _import_warnings(
            ctx,
            payload=bundle.get("document") or {},
            content=content,
            grade=str(fields["source_quality"]),
            has_content=markdown is not None,
            narrowed=narrowed and content.markdown is not None,
        )
    ]
    document.version = new_local_version
    document.approved_by = None
    document.approved_at = None
    document.notes = None
    duplicate_of = (
        await _duplicate_of(ctx.session, content_hash=content_hash, exclude_id=document.id)
        if markdown is not None and content_hash is not None
        else None
    )
    document.duplicate_of = duplicate_of
    if duplicate_of:
        document.state = "duplicate"
        document.duplicate_of = duplicate_of
        warnings.append(
            DocumentWarning(
                code="duplicate_suspected",
                message=f"A near-duplicate of {duplicate_of} exists.",
            ).model_dump(mode="json")
        )
    document.warnings = warnings
    if markdown is not None and content_hash is not None:
        if duplicate_of is None:
            document.state = "ready"
        document.content_hash = content_hash
        ctx.session.add(
            DocumentVersion(
                id=new_id("ver"),
                document_id=document.id,
                version=new_local_version,
                content_hash=content_hash,
                content_md=markdown,
                size_bytes=len(markdown.encode("utf-8")),
                created_at=now,
            )
        )
    else:
        document.state = "received"
        document.content_hash = _identity_hash(
            ctx.peer, str(document.origin_document_id), int(fields["origin_version"])
        )
    document.updated_at = now
    await ctx.session.flush()
    await _audit(
        ctx.session,
        action="document_imported",
        document_id=document.id,
        detail={
            "peer_instance_id": ctx.peer.instance_id,
            "origin_document_id": document.origin_document_id,
            "origin_version": fields["origin_version"],
            "content_mode": content.mode,
            "upgraded": True,
            "previous_local_version": new_local_version - 1,
        },
    )
    await _maybe_auto_approve(
        ctx,
        document,
        has_content=markdown is not None and duplicate_of is None,
        locally_refused=previous_state in LOCAL_REFUSED_STATES,
    )
    return True


def _change_restores_withdrawn(change: dict[str, Any], document: Document) -> bool:
    """Whether a non-deleted change may return a locally refused document to the queue.

    A locally rejected or withdrawn document returns only when the peer reports
    ``approved`` (PROTOCOL §17.6 step 2). A copy withdrawn by the peer's own tombstone
    (``notes == "peer_withdrawal"``) also returns on the live change that follows a
    role-change tombstone, because that row carries the document's current state
    (``indexed``), not ``approved``.
    """
    state = str(change.get("state") or "")
    if state == "approved":
        return True
    return (
        document.state == "withdrawn"
        and document.notes == "peer_withdrawal"
        and state in CORPUS_STATES
    )


async def _apply_change(ctx: SyncContext, change: Any) -> bool:
    document_id = _origin_document_id(change.get("document_id"))
    version = _change_version(change.get("version"))
    deleted = change.get("deleted", False)
    if deleted is None:
        deleted = False
    if document_id is None or version is None or not isinstance(deleted, bool):
        # A malformed row is the peer's document failure, not the sync's: record it and let
        # the cursor move past it so one bad row cannot wedge the feed (FED-12).
        await _reject_change(ctx, change, code="invalid_change")
        return False
    existing = await _local_document(ctx.session, peer=ctx.peer, origin_document_id=document_id)
    if deleted:
        if existing is None or existing.deleted or existing.state == "withdrawn":
            return False
        if existing.state in CORPUS_STATES and ctx.lightrag is None:
            raise FederationSyncError(
                "index_removal_unavailable",
                "A withdrawal needs the indexed content removed first.",
                retryable=True,
            )
        await withdraw_document_record(
            ctx.session,
            document=existing,
            settings=ctx.settings,
            lightrag=ctx.lightrag or LightRAGClient(ctx.settings),
            publishers=ctx.publishers,
            methodology=ctx.methodology,
            reason="peer_withdrawal",
            actor_id=None,
        )
        return False

    previous_redistribution = existing.redistribution if existing is not None else ""
    if existing is not None:
        _apply_change_metadata(existing, change, ctx.settings)
        if version < int(existing.origin_version or 0):
            existing.updated_at = utcnow()
            return False
        known_hash = change.get("content_hash")
        if (
            version == int(existing.origin_version or 0)
            and known_hash
            and known_hash == existing.content_hash
        ):
            # The change row proves the content is unchanged: apply the licence and the
            # (possibly narrower) redistribution without fetching a bundle.
            existing.updated_at = utcnow()
            if existing.state in LOCAL_REFUSED_STATES and _change_restores_withdrawn(
                change, existing
            ):
                current = await latest_version(ctx.session, existing)
                existing.state = "ready" if current is not None else "received"
                existing.approved_by = None
                existing.approved_at = None
                existing.notes = None
                await _audit(
                    ctx.session,
                    action="document_requeued",
                    document_id=existing.id,
                    detail={
                        "peer_instance_id": ctx.peer.instance_id,
                        "origin_version": version,
                        "bundle_fetched": False,
                    },
                )
            return False

    try:
        bundle = await ctx.client.document(
            ctx.peer,
            document_id,
            include_interpretations=ctx.include_interpretations,
        )
    except FederationClientError as exc:
        if exc.status == 410 and existing is not None and existing.state != "withdrawn":
            if existing.state in CORPUS_STATES and ctx.lightrag is None:
                raise FederationSyncError(
                    "index_removal_unavailable",
                    "A withdrawal needs the indexed content removed first.",
                    retryable=True,
                ) from exc
            await withdraw_document_record(
                ctx.session,
                document=existing,
                settings=ctx.settings,
                lightrag=ctx.lightrag or LightRAGClient(ctx.settings),
                publishers=ctx.publishers,
                methodology=ctx.methodology,
                reason="peer_withdrawal",
                actor_id=None,
            )
            return False
        if exc.retryable:
            # A 5xx, 429 or transport failure can succeed later. Keep the cursor at the
            # previous page so the next sync fetches this document again; returning False
            # here would advance past it and lose the document (finding FED-15).
            raise FederationSyncError(exc.code, exc.detail, retryable=True) from exc
        return False
    approval_instance = str(_approval(bundle).get("instance_id") or "")
    if approval_instance and approval_instance != ctx.peer.instance_id:
        raise FederationSyncError(
            "invalid_bundle", "The bundle's approval does not belong to the peer."
        )
    content = _prepare_content(change, bundle, ctx.settings)
    if existing is None:
        if content.error is not None:
            return await _failed_document(ctx, change=change, bundle=bundle, error=content.error)
        return await _new_document(ctx, change=change, bundle=bundle, content=content)
    if version == int(existing.origin_version or 0):
        return await _same_version(
            ctx,
            existing,
            change=change,
            bundle=bundle,
            content=content,
            previous_redistribution=previous_redistribution,
        )
    return await _upgrade(ctx, existing, change=change, bundle=bundle, content=content)


async def _ensure_peer_active(session: AsyncSession, peer: FederationPeer) -> None:
    """Stop the run when the peer was blocked (or deleted) since it started (finding FED-7).

    The peer row is re-read from the database on every check, so a block committed by the
    operator or the verify path takes effect mid-sync instead of after the whole feed was
    imported.
    """
    row = (
        await session.execute(
            select(FederationPeer.status, FederationPeer.blocked_reason).where(
                FederationPeer.id == peer.id
            )
        )
    ).one_or_none()
    if row is None:
        raise FederationSyncError("peer_unknown", "The peer was deleted during the sync.")
    status, blocked_reason = row
    if status == "blocked":
        raise FederationSyncError("peer_blocked", blocked_reason or "The peer is blocked.")


async def run_federation_sync_job(
    session: AsyncSession,
    *,
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    job: JobRow,
    lightrag: LightRAGClient | None = None,
    publishers: PublisherRegistry | None = None,
    methodology: Methodology | None = None,
) -> int:
    """Walk one peer's feed from the stored cursor. Returns the number of imported documents."""
    peer_id = str((job.payload or {}).get("peer_id") or "")
    peer = await session.get(FederationPeer, peer_id)
    if peer is None:
        raise FederationSyncError("peer_unknown", "The peer of this job no longer exists.")
    if not peer.pull:
        return 0
    if peer.status == "blocked":
        raise FederationSyncError("peer_blocked", peer.blocked_reason or "The peer is blocked.")
    if peer.consecutive_failures >= settings.federation_circuit_failures:
        opened = peer.updated_at or peer.created_at
        if utcnow() - opened < timedelta(seconds=settings.federation_circuit_reset_seconds):
            raise FederationSyncError(
                "circuit_open",
                "The peer circuit breaker is open; the next attempt is allowed after its cooldown.",
                retryable=True,
            )
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        raise FederationSyncError("setup_required", "The instance is not initialised.")
    key_row = await active_instance_key(session)
    if key_row is None:
        key_row = await ensure_instance_key(session, settings)
        await session.flush()
    include_interpretations = bool((job.payload or {}).get("include_interpretations", False))
    ctx = SyncContext(
        session=session,
        peer=peer,
        client=FederationClient(
            settings=settings, instance_id=instance.id, key_row=key_row, transport=transport
        ),
        settings=settings,
        lightrag=lightrag,
        publishers=publishers or PublisherRegistry.from_path(settings.publisher_list_path),
        methodology=methodology
        or Methodology.load(settings.checklist_dir, settings.pattern_list_path),
        include_interpretations=include_interpretations,
    )
    imported = 0
    try:
        while True:
            await _ensure_peer_active(session, peer)
            request_cursor = peer.last_cursor
            page = await ctx.client.changes(
                peer,
                cursor=request_cursor,
                limit=settings.federation_page_size,
                include_interpretations=ctx.include_interpretations,
            )
            data = page.get("data")
            if not isinstance(data, list):
                raise FederationSyncError("invalid_change", "The change page has no data list.")
            for change in data:
                await _ensure_peer_active(session, peer)
                if await _apply_change(ctx, change):
                    imported += 1
            # A block may have arrived during the last bundle fetch of the page; discard
            # the page instead of committing imports after the block.
            await _ensure_peer_active(session, peer)
            next_cursor = page.get("next_cursor")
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
        # A block is an operator decision, not a peer failure: it must not feed the
        # circuit breaker that gates the next sync after an unblock.
        if getattr(exc, "code", "") != "peer_blocked":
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
    include_interpretations: bool = False,
) -> JobRow:
    """Enqueue one sync job per peer; a running job coalesces the request.

    ``include_interpretations`` applies to this run only and is never stored on the
    peer (D174). A queued job that has not started yet can be widened so an explicit
    interpretation sync is not silently swallowed by coalescing.
    """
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
        if (
            include_interpretations
            and existing.state == "queued"
            and not (existing.payload or {}).get("include_interpretations", False)
        ):
            existing.payload = {**(existing.payload or {}), "include_interpretations": True}
            await session.flush()
        return existing
    payload: dict[str, Any] = {"peer_id": peer.id}
    if include_interpretations:
        payload["include_interpretations"] = True
    job = JobRow(
        id=new_id("job"),
        kind="federation_sync",
        state="queued",
        payload=payload,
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
