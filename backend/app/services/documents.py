"""Document submission, review and indexing (PROTOCOL §8).

Content is untrusted data. Submission stores a parsed Markdown version and warnings;
approval is the only path into LightRAG. Indexing runs in the worker with
``file_source = <doc_id>@v<version>`` so stored evidence keeps a resolvable provenance.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, NoReturn

from pydantic import ValidationError
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.expression import UnaryExpression

from app.contracts.api import (
    BulkDeleteItem,
    BulkDeleteRequest,
    BulkDeleteResponse,
    BulkQualityItem,
    BulkQualityRequest,
    BulkQualityResponse,
    DocumentApproval,
    DocumentEstimate,
    DocumentFigure,
    DocumentInfo,
    DocumentMetadata,
    DocumentSelection,
    DocumentWarning,
    ExtractionInfo,
    IndexingStatusItem,
    IndexingStatusResponse,
    PeerSummary,
    ReviewQueueFilters,
    ReviewQueueSort,
    SortDirection,
)
from app.contracts.enums import DocumentRole, TurnType
from app.core.config import Settings
from app.core.errors import AppError
from app.core.ids import new_id, sha256_text, utcnow
from app.db.models import AuditLog, Document, DocumentVersion, Instance, Result
from app.db.models import Job as JobRow
from app.llm.client import LLMClient
from app.pipeline.runner import PipelineError
from app.retrieval.lightrag import LightRAGClient, LightRAGError
from app.services.checks import create_check_job
from app.services.federation.changes import record_document_change
from app.services.image_input import extract_image_text, prepare_image
from app.services.input_reader import (
    FetchedDocument,
    UrlFetchError,
    read_file_bytes_with_meta,
)
from app.services.methodology import Methodology
from app.services.methodology_overrides import effective_methodology_for
from app.services.pdf_ocr import PdfOcr, merge_ocr_extraction, ocr_scanned_pdf, pdf_page_texts
from app.services.publishers import PublisherRegistry
from app.services.text_cleanup import strip_publisher_footer

logger = logging.getLogger(__name__)

# A running index job older than this is treated as abandoned. The worker's LightRAG wait
# is bounded at 900 seconds, so a job still "running" after 20 minutes cannot make progress.
INDEX_JOB_STALE_AFTER = timedelta(minutes=20)


def _table_markdown(table: list[list[str | None]]) -> str | None:
    """Render one table after dropping empty rows and columns.

    pdfplumber returns merged headers and cover-page artifacts as tables with many empty
    cells. Dropping all-empty rows and columns cut the empty-cell ratio on the five real
    evaluation PDFs from 0.40 to 0.22 without losing any expected table token. A fragment
    that collapses below two rows or two columns is not a table and is skipped.
    """
    rows = [
        [" ".join((cell or "").split()).replace("|", "\\|") for cell in row]
        for row in table
        if row and any((cell or "").strip() for cell in row)
    ]
    if not rows:
        return None
    width = max(len(row) for row in rows)
    padded = [row + [""] * (width - len(row)) for row in rows]
    keep = [index for index in range(width) if any(row[index] for row in padded)]
    if len(padded) < 2 or len(keep) < 2:
        return None
    trimmed = [[row[index] for index in keep] for row in padded]
    width = len(keep)
    lines = ["| " + " | ".join(trimmed[0]) + " |"]
    lines.append("| " + " | ".join(["---"] * width) + " |")
    lines.extend("| " + " | ".join(row) + " |" for row in trimmed[1:])
    return "\n".join(lines)


def extract_pdf_tables(data: bytes, *, max_pages: int = 20, max_tables: int = 10) -> str:
    """Return PDF tables as Markdown blocks, bounded by page and table count."""
    try:
        from io import BytesIO

        import pdfplumber

        sections: list[str] = []
        with pdfplumber.open(BytesIO(data)) as pdf:
            for page_number, page in enumerate(pdf.pages[:max_pages], start=1):
                for table_index, table in enumerate(page.extract_tables(), start=1):
                    markdown = _table_markdown(table)
                    if markdown is None:
                        continue
                    sections.append(
                        f"## Table: page {page_number} table {table_index}\n\n{markdown}"
                    )
                    if len(sections) >= max_tables:
                        return "\n\n".join(sections)
        return "\n\n".join(sections)
    except Exception:
        logger.warning("pdf_table_extraction_failed")
        return ""


async def parse_pdf_assets(
    data: bytes,
    *,
    settings: Settings,
    user_id: str | None,
    request_id: str | None = None,
    api_key_id: str | None = None,
) -> tuple[str, list[dict[str, Any]], list[str], int, PdfOcr | None]:
    """Return (table_markdown, figures, sections, page_count, ocr) for a PDF.

    Scanned pages are transcribed instead of described as figures, so the text keeps its
    reading order and is not paid for twice. Vision calls carry the caller's request id so
    a batch can aggregate their usage.
    """
    tables = extract_pdf_tables(data)
    page_texts = pdf_page_texts(data)
    ocr = await ocr_scanned_pdf(
        data,
        settings=settings,
        user_id=user_id,
        request_id=request_id,
        api_key_id=api_key_id,
        page_texts=page_texts,
    )
    sections: list[str] = [ocr.text] if ocr.text else []
    figures: list[dict[str, Any]] = []
    # Pages already transcribed by OCR would otherwise be described a second time and
    # their text duplicated under a figure heading.
    transcribed = set(ocr.pages)
    images = [(page, image) for page, image in extract_pdf_images(data) if page not in transcribed]
    llm = LLMClient(
        settings,
        consumer="vision",
        request_id=request_id,
        api_key_id=api_key_id,
    )
    for index, (page_number, image_bytes) in enumerate(images, start=1):
        try:
            prepared = prepare_image(image_bytes, "image/png", settings)
            vision = await extract_image_text(llm, prepared, user_id=user_id)
        except (UrlFetchError, Exception):
            continue
        label = f"Page {page_number} image {index}"
        figures.append(
            {
                "id": new_id("fig"),
                "page": page_number,
                "number": str(index),
                "caption": label,
                "description": vision.description,
                "description_source": "vision",
                "description_model_id": "fs-vision",
                "editor_checked": False,
                "created_at": utcnow().isoformat(),
            }
        )
        sections.append(f"## Figure: {label}\n\n{vision.description}\n\n{vision.text}")
    pages = len(page_texts) if page_texts else max(1, len(data) // 100_000 + 1)
    return tables, figures, sections, pages, ocr if ocr.pages else None


def extract_pdf_images(data: bytes, limit: int = 5) -> list[tuple[int, bytes]]:
    """Return up to ``limit`` embedded PDF images with their 1-based page number."""
    try:
        from io import BytesIO

        from pypdf import PdfReader

        reader = PdfReader(BytesIO(data))
        images: list[tuple[int, bytes]] = []
        for page_number, page in enumerate(reader.pages, start=1):
            for image in page.images:
                payload = getattr(image, "data", None)
                if isinstance(payload, bytes) and payload:
                    images.append((page_number, payload))
                if len(images) >= limit:
                    return images
        return images
    except Exception:
        logger.warning("pdf_image_extraction_failed")
        return []


_INJECTION = re.compile(
    r"(ignore (all )?(previous|prior|above) instructions|system prompt|"
    r"you are now|developer message|jailbreak|do not follow the rules)",
    re.IGNORECASE,
)


def injection_suspected(content: str) -> bool:
    """True when the text contains instruction-like phrasing; it never changes the text."""
    return bool(_INJECTION.search(content))


def _warnings(
    *,
    content: str,
    language: str,
    supported: list[str],
    license_: str | None,
    quality: str,
    duplicate_of: str | None,
) -> list[DocumentWarning]:
    warnings: list[DocumentWarning] = []
    if duplicate_of:
        warnings.append(
            DocumentWarning(
                code="duplicate_suspected",
                message=f"A near-duplicate of {duplicate_of} exists.",
            )
        )
    if language not in supported:
        warnings.append(
            DocumentWarning(
                code="unsupported_language",
                message=f"The document language {language!r} is not supported.",
            )
        )
    if not license_:
        warnings.append(
            DocumentWarning(
                code="license_missing",
                message="No license is recorded; the editor must confirm the metadata.",
            )
        )
    if quality == "D":
        warnings.append(
            DocumentWarning(
                code="low_source_grade",
                message="The publisher resolves to source grade D.",
            )
        )
    if injection_suspected(content):
        warnings.append(
            DocumentWarning(
                code="injection_suspected",
                message="The document contains text that looks like an instruction.",
            )
        )
    return warnings


def _ocr_warning(extraction: dict[str, Any] | None) -> DocumentWarning | None:
    """Make OCR transcription visible in the editorial queue; never silently trust it."""
    pages = int((extraction or {}).get("ocr_pages") or 0)
    if pages <= 0:
        return None
    message = (
        f"{pages} scanned page(s) were transcribed by OCR; check the reading order "
        "against the original."
    )
    if (extraction or {}).get("ocr_truncated"):
        message += " The page cap left later scanned pages untranscribed."
    return DocumentWarning(code="ocr_transcription", message=message)


def document_to_api(
    document: Document,
    *,
    version: DocumentVersion | None,
    show_identity: bool,
    warnings: list[DocumentWarning] | None = None,
) -> DocumentInfo:
    approval = None
    if document.approved_at and document.approved_by:
        approval = DocumentApproval(
            approved_at=document.approved_at,
            approved_by=document.approved_by if show_identity else "usr_redacted",
            note=document.notes,
            method=document.approval_method or "editor",
            peer_instance_id=document.via_instance_id,
        )
    figures = [
        DocumentFigure.model_validate(item)
        for item in (document.figures or [])
        if isinstance(item, dict)
    ]
    # An imported document's chain is the peer that authored it; a local document's chain
    # is its own approval. Multi-hop chains are refused at export (PROTOCOL §17.4).
    provenance_chain: list[dict[str, Any]] = []
    if document.via_instance_id is not None:
        provenance_chain.append(
            {
                "instance_id": document.origin_instance_id,
                "approved_at": document.peer_approved_at,
            }
        )
    elif document.approved_at is not None:
        provenance_chain.append(
            {"instance_id": document.origin_instance_id, "approved_at": document.approved_at}
        )
    return DocumentInfo(
        id=document.id,
        version=document.version,
        content_hash=document.content_hash,
        title=document.title,
        publisher=document.publisher,
        authors=list(document.authors or []),
        publication_date=document.publication_date,
        url=document.url,
        doi=document.doi,
        dataset_id=document.dataset_id,
        source_quality=document.source_quality,
        source_quality_basis=dict(document.source_quality_basis or {}),
        document_role=DocumentRole(
            getattr(document, "document_role", None) or DocumentRole.EVIDENCE.value
        ),
        domain_tags=list(document.domain_tags or []),
        language=document.language,
        license=document.license,
        redistribution=document.redistribution,
        curator_organization=document.curator_organization,
        origin_instance_id=document.origin_instance_id,
        origin_document_id=document.origin_document_id,
        origin_version=document.origin_version,
        via_instance_id=document.via_instance_id,
        peer_approved_at=document.peer_approved_at if show_identity else None,
        peer_summary=_stored_peer_summary(document) if show_identity else None,
        provenance_chain=provenance_chain,
        content_type=document.content_type,
        size_bytes=version.size_bytes if version else 0,
        state=document.state,
        warnings=warnings if warnings is not None else _stored_warnings(document),
        duplicate_of=document.duplicate_of,
        submitted_by=document.submitted_by if show_identity else None,
        approval=approval,
        figures=figures,
        extraction=(
            ExtractionInfo.model_validate(version.extraction)
            if show_identity and version is not None and version.extraction
            else None
        ),
        approval_preselected=document.state in {"ready", "parsed"} and not document.warnings,
        created_at=document.created_at,
        updated_at=document.updated_at,
        deleted=document.deleted,
    )


def _stored_peer_summary(document: Document) -> PeerSummary | None:
    """Validate a stored peer summary, ignoring a poisoned row instead of raising (FED-12).

    Bundles are validated on import, but a row written before that guard (or by an earlier
    version) must not turn a read endpoint into a 500. An unreadable summary is treated as
    absent; the document itself stays fully readable.
    """
    if not document.peer_summary:
        return None
    try:
        return PeerSummary.model_validate(document.peer_summary)
    except (ValidationError, TypeError, ValueError):
        return None


def _stored_warnings(document: Document) -> list[DocumentWarning]:
    """Validate stored warnings one by one; a malformed entry is skipped, never raised."""
    warnings: list[DocumentWarning] = []
    stored: list[Any] = list(document.warnings or [])
    for item in stored:
        if not isinstance(item, dict):
            continue
        try:
            warnings.append(DocumentWarning.model_validate(item))
        except (ValidationError, TypeError, ValueError):
            continue
    return warnings


async def latest_version(session: AsyncSession, document: Document) -> DocumentVersion | None:
    """The version row that belongs to ``document.version``.

    History rows of older versions stay for citations, but they are not the current
    document: a metadata-only federation upgrade advances ``document.version`` without a
    row, and the old text must not become approvable again.
    """
    return (
        await session.execute(
            select(DocumentVersion).where(
                DocumentVersion.document_id == document.id,
                DocumentVersion.version == document.version,
            )
        )
    ).scalar_one_or_none()


def _estimate(
    content: str,
    figures: list[dict[str, Any]],
    *,
    page_count: int = 0,
    ocr_pages: int = 0,
) -> DocumentEstimate:
    pages = page_count or max(1, len(content) // 3000 + 1)
    figure_count = len(figures)
    vision_calls = figure_count + ocr_pages
    estimated = round(vision_calls * 0.003 + pages * 0.0001, 6)
    return DocumentEstimate(
        pages=pages,
        figures=figure_count,
        vision_calls=vision_calls,
        estimated_usd=estimated,
        exceeds_budget=False,
    )


def _raw_media_type(raw_bytes: bytes | None, media_type: str | None) -> str | None:
    """Keep the stored original's media type comparable and inside the column limit."""
    if raw_bytes is None:
        return None
    normalized = (media_type or "application/octet-stream").split(";", 1)[0].strip().lower()
    return (normalized or "application/octet-stream")[:100]


async def url_document_content_with_meta(
    page: FetchedDocument, *, settings: Settings
) -> tuple[str, str, dict[str, Any]]:
    """Optionally add PDF table Markdown to a fetched URL document.

    The raw bytes are already bounded by the URL fetch limit. Table extraction stays in a
    thread so a 20-page PDF cannot block the request's event loop. No vision call happens
    here; figures remain a separate, explicitly budgeted step.
    """
    extraction = dict(page.extraction or {})
    if (
        settings.url_pdf_tables_enabled
        and page.content_type == "application/pdf"
        and page.raw_bytes
    ):
        tables = await asyncio.to_thread(extract_pdf_tables, page.raw_bytes)
        if tables.strip():
            extraction = {
                **extraction,
                "tables": max(int(extraction.get("tables", 0)), 1),
                "tables_appended": 1,
            }
            return (
                "\n\n".join(part for part in [page.text, tables] if part.strip()),
                "text/markdown",
                extraction,
            )
    return page.text, page.content_type, extraction


async def url_document_content(page: FetchedDocument, *, settings: Settings) -> tuple[str, str]:
    text, content_type, _extraction = await url_document_content_with_meta(page, settings=settings)
    return text, content_type


async def create_document(
    session: AsyncSession,
    *,
    settings: Settings,
    publishers: PublisherRegistry,
    instance: Instance,
    user_id: str | None,
    content: str,
    content_type: str,
    size_bytes: int,
    metadata: DocumentMetadata,
    detected_language: str,
    unsupported_language: bool,
    source_url: str | None,
    figures: list[dict[str, Any]] | None = None,
    force: bool = False,
    batch_id: str | None = None,
    source_name: str | None = None,
    raw_bytes: bytes | None = None,
    raw_media_type: str | None = None,
    extraction: dict[str, Any] | None = None,
) -> tuple[Document, DocumentVersion, list[DocumentWarning], str | None, DocumentEstimate]:
    content = content.strip()
    if not content:
        raise ValueError("empty document")
    content_hash = sha256_text(content)
    existing = (
        await session.execute(
            select(Document)
            .where(Document.content_hash == content_hash, Document.deleted.is_(False))
            .order_by(Document.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    duplicate_of = None
    if existing is not None and not force:
        duplicate_of = existing.id
    publisher = (
        metadata.publisher or existing.publisher if existing else metadata.publisher
    ) or "Unknown"
    url = metadata.url or source_url or (existing.url if existing else None)
    doi = metadata.doi or (existing.doi if existing else None)
    quality = publishers.resolve(publisher=publisher, url=url, doi=doi)
    if metadata.source_quality_override:
        quality_grade = metadata.source_quality_override.upper()
        basis = {"source": "document_override", "entry": "submission"}
    else:
        quality_grade = quality.grade
        basis = quality.basis.model_dump(mode="json")
    language = metadata.language or detected_language
    warnings = _warnings(
        content=content,
        language=language,
        supported=settings.supported_languages,
        license_=metadata.license,
        quality=quality_grade,
        duplicate_of=duplicate_of,
    )
    ocr_warning = _ocr_warning(extraction)
    if ocr_warning is not None:
        warnings.append(ocr_warning)
    now = utcnow()
    document_id = new_id("doc")
    document = Document(
        id=document_id,
        title=(metadata.title or "Untitled document")[:500],
        publisher=publisher[:300],
        authors=list(metadata.authors or []),
        publication_date=metadata.publication_date,
        url=url,
        doi=doi,
        dataset_id=metadata.dataset_id,
        source_quality=quality_grade,
        source_quality_basis=basis,
        document_role=metadata.document_role.value,
        domain_tags=list(metadata.domain_tags or []),
        language=language,
        license=metadata.license,
        redistribution=metadata.redistribution or "metadata_only",
        curator_organization=instance.organization,
        origin_instance_id=instance.id,
        origin_document_id=document_id,
        content_hash=content_hash,
        state="duplicate" if duplicate_of else ("warning" if warnings else "ready"),
        version=1,
        content_type=content_type,
        warnings=[item.model_dump(mode="json") for item in warnings],
        figures=figures or [],
        duplicate_of=duplicate_of,
        batch_id=batch_id,
        submitted_by=user_id,
        deleted=False,
        created_at=now,
        updated_at=now,
    )
    version = DocumentVersion(
        id=new_id("ver"),
        document_id=document_id,
        version=1,
        content_hash=content_hash,
        content_md=content,
        file_path=source_name,
        raw_bytes=raw_bytes,
        raw_media_type=_raw_media_type(raw_bytes, raw_media_type),
        extraction=extraction,
        size_bytes=size_bytes,
        created_at=now,
    )
    session.add_all([document, version])
    await session.flush()
    return (
        document,
        version,
        warnings,
        duplicate_of,
        _estimate(
            content,
            figures or [],
            page_count=int((extraction or {}).get("pages") or 0),
            ocr_pages=int((extraction or {}).get("ocr_pages") or 0),
        ),
    )


# A document that never entered the corpus can be removed outright. Approval starts the
# indexing pipeline, so from `approved` on the row may be citable: deleting it would hide
# the row while LightRAG kept serving the content and past results kept their provenance.
# Such a document must be withdrawn instead (PROTOCOL §8.5, §8.9).
_CORPUS_DOCUMENT_STATES = frozenset({"approved", "indexing", "indexed", "withdrawn"})


def document_is_deletable(document: Document) -> bool:
    """True when a submission has not entered the corpus and may be soft-deleted."""
    return not document.deleted and document.state not in _CORPUS_DOCUMENT_STATES


def apply_source_quality(
    document: Document,
    grade: str,
    *,
    actor_id: str,
    list_version: str,
) -> str:
    """Set an editorial source grade and keep the stored warning list honest.

    The grade is metadata, not corpus content: changing it does not re-index or enqueue
    rechecks. The caller records the audit entry. The basis marks a document-level
    override, so a later publisher-list release cannot silently replace it.
    """
    previous = document.source_quality
    document.source_quality = grade
    document.source_quality_basis = {
        "source": "document_override",
        "list_version": list_version,
        "entry": f"editorial:{actor_id}",
        "declared_grade": grade,
    }
    warnings = [
        dict(item) for item in (document.warnings or []) if item.get("code") != "low_source_grade"
    ]
    if grade == "D":
        warnings.append(
            {
                "code": "low_source_grade",
                "message": "The publisher resolves to source grade D.",
            }
        )
    document.warnings = warnings
    document.updated_at = utcnow()
    return previous


async def change_document_role(
    session: AsyncSession,
    document: Document,
    role: DocumentRole,
    *,
    actor_id: str,
    note: str | None = None,
) -> DocumentRole:
    """Change the evidence/interpretation role and keep export peers in step.

    Leaving evidence is a withdrawal in the evidence export scope: a default peer that
    already holds the document must be told to remove it. Turning a withdrawn
    interpretation back into evidence is an ordinary change. The caller commits.
    """
    previous = DocumentRole(document.document_role or DocumentRole.EVIDENCE.value)
    if role is previous:
        return previous
    in_corpus = document.state in {"approved", "indexing", "indexed"}
    document.document_role = role.value
    document.updated_at = utcnow()
    if in_corpus:
        if previous is DocumentRole.EVIDENCE and role is DocumentRole.INTERPRETATION:
            # The tombstone belongs to the evidence scope so a default export sees it.
            # A peer that explicitly includes interpretations also gets the new role as a
            # normal change after the tombstone and can re-import the document as such.
            await record_document_change(
                session, document=document, deleted=True, document_role=previous.value
            )
            await record_document_change(session, document=document)
        else:
            await record_document_change(session, document=document)
        instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
        if instance is not None:
            await update_corpus_version(session, instance)
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user",
            action="document_role_changed",
            object_type="document",
            object_id=document.id,
            detail={
                "document_role": role.value,
                "previous_document_role": previous.value,
                "note": note,
            },
            created_at=utcnow(),
        )
    )
    return previous


async def update_corpus_version(session: AsyncSession, instance: Instance) -> None:
    docs = (
        await session.execute(
            select(
                Document.id,
                Document.version,
                Document.content_hash,
                Document.source_quality,
                Document.document_role,
            ).where(Document.deleted.is_(False), Document.state == "indexed")
        )
    ).all()
    payload = json.dumps(sorted([list(row) for row in docs]), sort_keys=True)
    instance.corpus_version = "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()
    instance.updated_at = utcnow()


# An index job may only insert a document that is still explicitly approved (hard
# invariant 5). The review, restart and re-index flows all set the document back to
# ``approved`` before they enqueue the job, so a job that finds any other state belongs
# to a superseded approval and must not touch LightRAG (H6).
_INDEX_JOB_ALLOWED_STATES = frozenset({"approved"})


def index_job_abort_reason(
    *,
    deleted: bool,
    state: str,
    document_version: int,
    job_version: int | None,
) -> str | None:
    """Why a queued index job must not insert into LightRAG, or ``None`` when it may.

    A job was queued when a reviewer approved one version. If the document is then
    rejected, withdrawn through its tombstone, deleted or upgraded by a peer, the queue
    entry survives for a long time (document indexing has the lowest worker priority), so
    the run itself has to re-check the approval it was queued for. The check is pure so
    the unit gate can cover every state without a database.
    """
    if deleted:
        return "document_deleted"
    if job_version is not None and job_version != document_version:
        return "stale_index_job"
    if state not in _INDEX_JOB_ALLOWED_STATES:
        return "document_not_approved"
    return None


def index_job_lost_approval_reason(
    *,
    deleted: bool,
    state: str,
    document_version: int,
    job_version: int | None,
) -> str | None:
    """Why an index insert that already happened must be removed again.

    Between the pre-check and the end of the LightRAG wait an editor can reject or
    withdraw the document and a peer upgrade can replace it. The job set ``indexing``
    itself before the insert, so any other state means the approval it started under is
    gone and the inserted source would be evidence nobody approved.
    """
    if deleted:
        return "document_deleted"
    if job_version is not None and job_version != document_version:
        return "stale_index_job"
    if state != "indexing":
        return "document_state_changed"
    return None


def _abort_index_job(*, code: str, detail: str) -> NoReturn:
    """Fail the job through the worker with a code the review page can show.

    ``PipelineError`` is the worker's structured job-failure channel, so the job ends as
    ``failed`` with this code instead of silently indexing stale content.
    """
    raise PipelineError(code, detail, retryable=False)


def _index_job_abort_detail(
    *, code: str, state: str, document_version: int, job_version: int | None
) -> str:
    if code == "document_deleted":
        return "The document was deleted after its index job was queued."
    if code == "document_not_approved":
        return f"The document is now {state!r}; only an approved document may be indexed."
    if code == "stale_index_job":
        return (
            f"The job was queued for version {job_version}, "
            f"the document is now version {document_version}."
        )
    return "The document changed after its index job was queued."


async def cancel_queued_index_jobs_for_documents(
    session: AsyncSession, document_ids: list[str], *, reason: str
) -> dict[str, int]:
    """Cancel queued ``document_index`` jobs for many documents in one query.

    A bulk deletion must close the queued window for every document it removes. One
    query over the job payload keeps a filtered selection bounded to a single round trip
    instead of one job query per document.
    """
    if not document_ids:
        return {}
    jobs = (
        (
            await session.execute(
                select(JobRow).where(
                    JobRow.kind == "document_index",
                    JobRow.state == "queued",
                    JobRow.payload["document_id"].astext.in_(document_ids),
                )
            )
        )
        .scalars()
        .all()
    )
    now = utcnow()
    counts: dict[str, int] = {}
    for job in jobs:
        document_id = str((job.payload or {}).get("document_id") or "")
        if not document_id:
            continue
        job.state = "cancelled"
        job.error = {
            "code": "index_job_cancelled",
            "message": reason[:500],
            "retryable": False,
        }
        job.finished_at = now
        job.locked_by = None
        job.locked_at = None
        counts[document_id] = counts.get(document_id, 0) + 1
    return counts


async def cancel_queued_index_jobs(session: AsyncSession, document_id: str, *, reason: str) -> int:
    """Cancel queued ``document_index`` jobs for one document and return the count.

    A queued job was queued for the content the reviewer saw. Rejection, withdrawal,
    deletion, a tombstone or a new version invalidates that approval, so the job must not
    stay claimable while it waits behind interactive checks. Jobs already running
    re-check their approval after the LightRAG wait; this only closes the queued window.
    """
    counts = await cancel_queued_index_jobs_for_documents(session, [document_id], reason=reason)
    return counts.get(document_id, 0)


async def run_document_index_job(
    session: AsyncSession,
    *,
    settings: Settings,
    lightrag: LightRAGClient,
    job: JobRow,
) -> None:
    payload = job.payload or {}
    document_id = str(payload.get("document_id") or "")
    raw_version = payload.get("version")
    if raw_version is None:
        # The explicit re-index flow queues a job without a version: it only ever selects
        # documents in ``approved`` or ``indexed`` and sets them back to ``approved``.
        job_version: int | None = None
    else:
        try:
            job_version = int(raw_version)
        except (TypeError, ValueError):
            _abort_index_job(
                code="invalid_index_job",
                detail=f"The index job carries an invalid version {raw_version!r}.",
            )
    # Lock the row before looking at the approval: a rejection, withdrawal, tombstone or
    # peer upgrade commits a state change while this job is queued, and the check below
    # must see it (H6).
    document = await session.get(Document, document_id, with_for_update=True)
    if document is None:
        _abort_index_job(
            code="document_missing", detail="The document of this index job no longer exists."
        )
    reason = index_job_abort_reason(
        deleted=document.deleted,
        state=document.state,
        document_version=document.version,
        job_version=job_version,
    )
    if reason is not None:
        _abort_index_job(
            code=reason,
            detail=_index_job_abort_detail(
                code=reason,
                state=document.state,
                document_version=document.version,
                job_version=job_version,
            ),
        )
    version = await latest_version(session, document)
    if version is None:
        _abort_index_job(
            code="document_version_missing",
            detail="The approved version of this document has no stored text.",
        )
    if version.content_hash != document.content_hash:
        _abort_index_job(
            code="document_content_changed",
            detail="The stored version does not match the approved content hash.",
        )
    document.state = "indexing"
    document.updated_at = utcnow()
    await session.commit()
    file_source = f"{document.id}@v{document.version}"
    if payload.get("clean_before_insert"):
        # A restarted job may follow a partial insert. Remove the old source first; the
        # client retries a busy delete, and the insert waits out the async delete before
        # retrying (DECISIONS.md D83).
        await lightrag.delete_by_file_source([file_source])
        if not await lightrag.wait_until_sources_absent([file_source]):
            raise LightRAGError("LightRAG did not remove the previous document source")
    track_id = await lightrag.insert_text(
        content=strip_publisher_footer(version.content_md),
        file_source=file_source,
        title=document.title,
    )
    # Wait for this document's own LightRAG track. The global document list can be empty
    # right after the insert (the request is still queued), and another indexing job's
    # stale document must not hold this one back (DECISIONS.md D73).
    await lightrag.wait_until_track_processed(
        track_id,
        file_source=file_source,
        timeout_seconds=900,
    )
    # Re-check under the row lock. A withdrawal/tombstone that lands during the LightRAG
    # wait deletes the source only if the insert has already happened, so this job has to
    # remove what it just wrote instead of leaving the content as evidence (H6).
    document = (
        await session.execute(
            select(Document)
            .where(Document.id == document_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    lost: str | None
    if document is None:
        # A purge deleted the row while the LightRAG track was still running. The
        # withdrawal's LightRAG delete may have run before the insert landed, so this
        # job must remove its own source before failing (hard invariant 5).
        lost = "document_purged"
    else:
        lost = index_job_lost_approval_reason(
            deleted=document.deleted,
            state=document.state,
            document_version=document.version,
            job_version=job_version,
        )
        current = await latest_version(session, document)
        if current is None or current.content_hash != document.content_hash:
            lost = lost or "document_content_changed"
    if lost is not None:
        try:
            await lightrag.delete_by_file_source([file_source])
            removed = await lightrag.wait_until_sources_absent([file_source])
        except Exception as exc:
            logger.warning(
                "document_index_stale_cleanup_failed",
                extra={"event": "document", "document_id": document_id},
            )
            raise PipelineError(
                "index_cleanup_failed",
                f"The stale LightRAG source {file_source} could not be removed.",
                retryable=False,
            ) from exc
        if not removed:
            raise PipelineError(
                "index_cleanup_failed",
                f"The stale LightRAG source {file_source} could not be removed.",
                retryable=False,
            )
        detail = (
            "The document was permanently deleted while its index job was running."
            if document is None
            else _index_job_abort_detail(
                code=lost,
                state=document.state,
                document_version=document.version,
                job_version=job_version,
            )
        )
        _abort_index_job(code=lost, detail=detail)
    assert document is not None
    document.state = "indexed"
    document.updated_at = utcnow()
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is not None:
        await update_corpus_version(session, instance)
    publishers = PublisherRegistry.from_path(settings.publisher_list_path)
    methodology = await effective_methodology_for(
        session, settings.checklist_dir, settings.pattern_list_path
    )
    summary = await enqueue_rechecks_for_document(
        session,
        settings=settings,
        publishers=publishers,
        methodology=methodology,
        document=document,
        reason="corpus_changed",
    )
    _record_recheck_summary(document, summary)
    logger.info(
        "document_rechecks_enqueued",
        extra={
            "event": "document",
            "enqueued": summary["enqueued"],
            "skipped": summary["skipped_budget"],
        },
    )
    await session.commit()
    logger.info("document_indexed", extra={"event": "document", "document_id": document.id})


async def queue_review_counts(session: AsyncSession) -> dict[str, int]:
    rows = (
        await session.execute(
            select(Document.state, func.count(Document.id))
            .where(Document.deleted.is_(False))
            .group_by(Document.state)
        )
    ).all()
    counts = {str(state): int(count) for state, count in rows}
    return {
        "received": counts.get("received", 0),
        "ready": counts.get("ready", 0) + counts.get("parsed", 0),
        "warnings": counts.get("warning", 0),
        "duplicates": counts.get("duplicate", 0),
        "failed": counts.get("failed", 0),
        "approved": counts.get("approved", 0),
        "indexing": counts.get("indexing", 0),
        "indexed": counts.get("indexed", 0),
        "rejected": counts.get("rejected", 0),
        "withdrawn": counts.get("withdrawn", 0),
    }


# A filtered editorial action runs synchronously in one transaction. The cap bounds the
# request, the audit batch and the response; a larger set must be narrowed by filters
# (PROTOCOL §8.8).
BULK_SELECTION_MAX = 5000

_QUALITY_DOCUMENT_STATES = frozenset({"approved", "indexing", "indexed"})


@dataclass(slots=True)
class BulkSelection:
    """The documents a bulk editorial action may touch, plus why the rest were skipped."""

    matched: int
    documents: list[Document]
    ineligible: list[Document]
    missing_ids: list[str]
    skipped_reasons: dict[str, int]

    @property
    def eligible(self) -> int:
        return len(self.documents)

    @property
    def skipped(self) -> int:
        return sum(self.skipped_reasons.values())


def review_queue_statement(filters: ReviewQueueFilters) -> Select[Document]:
    """The one filter builder behind the queue and every filtered bulk action.

    Both surfaces must select the same set; a second copy of these predicates would drift
    and a filtered action would silently touch a different selection than the list the
    editor saw (PROTOCOL §8.6).
    """
    statement = select(Document).where(Document.deleted.is_(False))
    state = filters.state
    if state == "all":
        pass
    elif state == "ready":
        # The Ready count also includes parsed documents, so the count card and the
        # filter describe the same set.
        statement = statement.where(Document.state.in_(["ready", "parsed"]))
    elif state:
        statement = statement.where(Document.state == state)
    else:
        statement = statement.where(
            Document.state.in_(["received", "ready", "warning", "parsed", "duplicate"])
        )
    if filters.warning_code:
        # JSONB containment matches a complete warning even though each object also has
        # a message. The same predicate backs the visible queue and bulk selections.
        statement = statement.where(Document.warnings.contains([{"code": filters.warning_code}]))
    if filters.q:
        needle = f"%{filters.q.strip()}%"
        statement = statement.where(
            or_(
                Document.title.ilike(needle),
                Document.publisher.ilike(needle),
                Document.url.ilike(needle),
            )
        )
    if filters.origin == "imported":
        statement = statement.where(Document.via_instance_id.is_not(None))
    elif filters.origin == "local":
        statement = statement.where(Document.via_instance_id.is_(None))
    if filters.source_quality:
        grade = filters.source_quality.upper()
        if grade not in {"A", "B", "C", "D"}:
            raise AppError(
                422, "invalid_source_quality", "The source quality must be A, B, C or D."
            )
        statement = statement.where(Document.source_quality == grade)
    if filters.document_role:
        statement = statement.where(Document.document_role == filters.document_role.value)
    if filters.publisher:
        statement = statement.where(Document.publisher.ilike(f"%{filters.publisher.strip()}%"))
    if filters.language:
        statement = statement.where(Document.language == filters.language)
    if filters.published_from:
        statement = statement.where(Document.publication_date >= filters.published_from)
    if filters.published_to:
        statement = statement.where(Document.publication_date <= filters.published_to)
    return statement


async def review_queue_total(session: AsyncSession, filters: ReviewQueueFilters) -> int:
    """How many documents match the filters, independent of the page limit."""
    statement = review_queue_statement(filters)
    count_statement = select(func.count()).select_from(statement.subquery())
    return int((await session.execute(count_statement)).scalar_one())


def review_queue_ordering(
    sort: ReviewQueueSort, direction: SortDirection
) -> list[UnaryExpression[Any]]:
    """Order the filtered review queue without changing its filter contract.

    Sorting is a presentation choice for the loaded list, never part of a filtered bulk
    selection. The whitelist also keeps caller input out of ``ORDER BY``. A deterministic
    tie-breaker makes the 200-row cut stable, and an absent publication date stays at the
    end in either direction rather than jumping ahead when the direction is reversed.
    """
    primary: Any
    if sort == "source_quality":
        # Grade letters happen to sort correctly today, but their meaning is ordinal and
        # not lexical. Unknown grades are absent values and sort last in both directions.
        primary = case(
            (Document.source_quality == "A", 0),
            (Document.source_quality == "B", 1),
            (Document.source_quality == "C", 2),
            (Document.source_quality == "D", 3),
            else_=None,
        )
    elif sort == "publication_date":
        primary = Document.publication_date
    elif sort == "title":
        primary = func.lower(func.trim(Document.title))
    elif sort == "publisher":
        primary = func.lower(func.trim(Document.publisher))
    elif sort == "language":
        primary = Document.language
    else:
        primary = Document.created_at
    ordered = primary.desc() if direction == "desc" else primary.asc()
    return [ordered.nulls_last(), Document.created_at.asc(), Document.id.asc()]


async def select_bulk_documents(
    session: AsyncSession,
    selector: DocumentSelection,
    *,
    eligible_condition: ColumnElement[bool],
    eligible_predicate: Callable[[str], bool],
) -> BulkSelection:
    """Resolve explicit ids or the queue filter into the set a bulk action may touch."""
    if selector.filters is not None:
        statement = review_queue_statement(selector.filters)
        count_statement = select(func.count()).select_from(statement.subquery())
        matched = int((await session.execute(count_statement)).scalar_one())
        eligible_statement = statement.where(eligible_condition)
        documents = list(
            (await session.execute(eligible_statement.order_by(Document.created_at, Document.id)))
            .scalars()
            .all()
        )
        if len(documents) > BULK_SELECTION_MAX:
            raise AppError(
                413,
                "selection_too_large",
                f"The selection matches {len(documents)} eligible documents; at most "
                f"{BULK_SELECTION_MAX} can be changed at once. Narrow the filters.",
            )
        skipped = matched - len(documents)
        reasons = {"invalid_state": skipped} if skipped else {}
        return BulkSelection(
            matched=matched,
            documents=documents,
            ineligible=[],
            missing_ids=[],
            skipped_reasons=reasons,
        )
    unique_ids = list(dict.fromkeys(selector.document_ids or []))
    rows = list(
        (
            await session.execute(
                select(Document).where(Document.id.in_(unique_ids), Document.deleted.is_(False))
            )
        )
        .scalars()
        .all()
    )
    by_id = {document.id: document for document in rows}
    missing_ids = [document_id for document_id in unique_ids if document_id not in by_id]
    ineligible = [
        by_id[document_id]
        for document_id in unique_ids
        if document_id in by_id and not eligible_predicate(by_id[document_id].state)
    ]
    documents = [
        by_id[document_id]
        for document_id in unique_ids
        if document_id in by_id and eligible_predicate(by_id[document_id].state)
    ]
    id_reasons: dict[str, int] = {}
    if missing_ids:
        id_reasons["not_found"] = len(missing_ids)
    if ineligible:
        id_reasons["invalid_state"] = len(ineligible)
    return BulkSelection(
        matched=len(unique_ids),
        documents=documents,
        ineligible=ineligible,
        missing_ids=missing_ids,
        skipped_reasons=id_reasons,
    )


def _check_expected_selection(selector: DocumentSelection, selection: BulkSelection) -> None:
    """Refuse to act when the eligible count changed after the caller previewed it."""
    if selector.dry_run or selector.expected_count is None:
        return
    if selector.expected_count == selection.eligible:
        return
    raise AppError(
        409,
        "selection_changed",
        f"The selection changed: {selection.eligible} documents are eligible now, "
        f"{selector.expected_count} were previewed.",
        extra={"matched": selection.matched, "eligible": selection.eligible},
    )


def _bulk_quality_results(
    selector: DocumentSelection,
    selection: BulkSelection,
    updated: dict[str, BulkQualityItem] | None,
) -> list[BulkQualityItem]:
    """Per-id outcomes for an explicit-id request; filtered requests stay aggregate-only."""
    if selector.document_ids is None:
        return []
    documents_by_id = {document.id: document for document in selection.documents}
    ineligible_by_id = {document.id: document for document in selection.ineligible}
    missing_ids = set(selection.missing_ids)
    results: list[BulkQualityItem] = []
    for document_id in dict.fromkeys(selector.document_ids):
        if updated is not None and document_id in updated:
            results.append(updated[document_id])
            continue
        if document_id in documents_by_id:
            document = documents_by_id[document_id]
            results.append(
                BulkQualityItem(
                    document_id=document_id,
                    state=document.state,
                    source_quality=document.source_quality,
                )
            )
            continue
        if document_id in ineligible_by_id:
            document = ineligible_by_id[document_id]
            results.append(
                BulkQualityItem(
                    document_id=document_id,
                    state=document.state,
                    source_quality=document.source_quality,
                    error="invalid_state",
                )
            )
            continue
        if document_id in missing_ids:
            results.append(BulkQualityItem(document_id=document_id, error="not_found"))
    return results


async def apply_bulk_quality(
    session: AsyncSession,
    *,
    selector: BulkQualityRequest,
    actor_id: str,
    list_version: str,
) -> BulkQualityResponse:
    """Set one source grade on every eligible document in the selection (PROTOCOL §8.8)."""
    selection = await select_bulk_documents(
        session,
        selector,
        eligible_condition=Document.state.in_(sorted(_QUALITY_DOCUMENT_STATES)),
        eligible_predicate=lambda state: state in _QUALITY_DOCUMENT_STATES,
    )
    _check_expected_selection(selector, selection)
    updated: dict[str, BulkQualityItem] = {}
    if not selector.dry_run:
        now = utcnow()
        for document in selection.documents:
            previous = apply_source_quality(
                document,
                selector.source_quality,
                actor_id=actor_id,
                list_version=list_version,
            )
            detail: dict[str, Any] = {
                "source_quality": selector.source_quality,
                "previous_source_quality": previous,
                "note": selector.note,
                "batch": True,
            }
            if selector.filters is not None:
                detail["selection"] = "filter"
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    actor_id=actor_id,
                    actor_type="user",
                    action="document_quality_changed",
                    object_type="document",
                    object_id=document.id,
                    detail=detail,
                    created_at=now,
                )
            )
            updated[document.id] = BulkQualityItem(
                document_id=document.id,
                state=document.state,
                source_quality=document.source_quality,
                previous_source_quality=previous,
            )
        if selection.documents:
            instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
            if instance is not None:
                await update_corpus_version(session, instance)
        if selector.filters is not None:
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    actor_id=actor_id,
                    actor_type="user",
                    action="document_quality_bulk_changed",
                    object_type="document_selection",
                    object_id=None,
                    detail={
                        "source_quality": selector.source_quality,
                        "note": selector.note,
                        "matched": selection.matched,
                        "eligible": selection.eligible,
                        "changed": len(updated),
                        "skipped": selection.skipped,
                        "filters": selector.filters.model_dump(mode="json", exclude_none=True),
                    },
                    created_at=now,
                )
            )
        await session.commit()
    return BulkQualityResponse(
        matched=selection.matched,
        eligible=selection.eligible,
        changed=len(updated),
        skipped=selection.skipped,
        skipped_reasons=selection.skipped_reasons,
        dry_run=selector.dry_run,
        results=_bulk_quality_results(selector, selection, None if selector.dry_run else updated),
    )


def _bulk_delete_results(
    selector: DocumentSelection, selection: BulkSelection
) -> list[BulkDeleteItem]:
    """Per-id outcomes for an explicit-id delete; filtered requests stay aggregate-only."""
    if selector.document_ids is None:
        return []
    documents_by_id = {document.id: document for document in selection.documents}
    ineligible_by_id = {document.id: document for document in selection.ineligible}
    missing_ids = set(selection.missing_ids)
    results: list[BulkDeleteItem] = []
    for document_id in dict.fromkeys(selector.document_ids):
        if document_id in documents_by_id:
            document = documents_by_id[document_id]
            results.append(BulkDeleteItem(document_id=document_id, previous_state=document.state))
            continue
        if document_id in ineligible_by_id:
            document = ineligible_by_id[document_id]
            results.append(
                BulkDeleteItem(
                    document_id=document_id,
                    previous_state=document.state,
                    error="invalid_state",
                )
            )
            continue
        if document_id in missing_ids:
            results.append(BulkDeleteItem(document_id=document_id, error="not_found"))
    return results


async def apply_bulk_delete(
    session: AsyncSession, *, selector: BulkDeleteRequest, actor_id: str
) -> BulkDeleteResponse:
    """Soft-delete every eligible document in the selection (PROTOCOL §8.8).

    Eligibility is the same rule as the single delete: a document that never entered the
    corpus. Corpus documents stay and are reported as skipped.
    """
    selection = await select_bulk_documents(
        session,
        selector,
        eligible_condition=Document.state.not_in(sorted(_CORPUS_DOCUMENT_STATES)),
        eligible_predicate=lambda state: state not in _CORPUS_DOCUMENT_STATES,
    )
    _check_expected_selection(selector, selection)
    deleted = 0
    if not selector.dry_run:
        now = utcnow()
        cancelled = await cancel_queued_index_jobs_for_documents(
            session,
            [document.id for document in selection.documents],
            reason="document_deleted",
        )
        for document in selection.documents:
            previous_state = document.state
            document.deleted = True
            document.updated_at = now
            if document.approved_at is not None:
                await record_document_change(session, document=document, deleted=True)
            detail: dict[str, Any] = {
                "state": previous_state,
                "duplicate_of": document.duplicate_of,
                "batch_id": document.batch_id,
                "cancelled_index_jobs": cancelled.get(document.id, 0),
                "batch": True,
            }
            if selector.filters is not None:
                detail["selection"] = "filter"
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    actor_id=actor_id,
                    actor_type="user",
                    action="document_deleted",
                    object_type="document",
                    object_id=document.id,
                    detail=detail,
                    created_at=now,
                )
            )
            deleted += 1
        if selector.filters is not None:
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    actor_id=actor_id,
                    actor_type="user",
                    action="document_bulk_deleted",
                    object_type="document_selection",
                    object_id=None,
                    detail={
                        "matched": selection.matched,
                        "eligible": selection.eligible,
                        "deleted": deleted,
                        "skipped": selection.skipped,
                        "filters": selector.filters.model_dump(mode="json", exclude_none=True),
                    },
                    created_at=now,
                )
            )
        await session.commit()
    return BulkDeleteResponse(
        matched=selection.matched,
        eligible=selection.eligible,
        deleted=deleted,
        skipped=selection.skipped,
        skipped_reasons=selection.skipped_reasons,
        dry_run=selector.dry_run,
        results=_bulk_delete_results(selector, selection),
    )


def index_job_anchor(job: JobRow) -> datetime:
    return job.locked_at or job.started_at or job.created_at


def index_job_is_stale(job: JobRow, *, now: datetime | None = None) -> bool:
    if job.state != "running":
        return False
    return (now or utcnow()) - index_job_anchor(job) > INDEX_JOB_STALE_AFTER


def index_job_is_aborted(job: JobRow | None, *, now: datetime | None = None) -> bool:
    if job is None:
        return True
    if job.state == "queued":
        return False
    if job.state == "running":
        return index_job_is_stale(job, now=now)
    return True


async def latest_index_job(session: AsyncSession, document_id: str) -> JobRow | None:
    return (
        await session.execute(
            select(JobRow)
            .where(
                JobRow.kind == "document_index",
                JobRow.payload["document_id"].astext == document_id,
            )
            .order_by(JobRow.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def latest_index_jobs(session: AsyncSession, document_ids: set[str]) -> dict[str, JobRow]:
    if not document_ids:
        return {}
    rows = (
        (
            await session.execute(
                select(JobRow)
                .where(
                    JobRow.kind == "document_index",
                    JobRow.payload["document_id"].astext.in_(list(document_ids)),
                )
                .order_by(JobRow.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    latest: dict[str, JobRow] = {}
    for job in rows:
        document_id = str((job.payload or {}).get("document_id") or "")
        if document_id in document_ids and document_id not in latest:
            latest[document_id] = job
    return latest


async def indexing_status(session: AsyncSession) -> IndexingStatusResponse:
    """Split indexing and failed-index documents into live and abandoned jobs.

    A document in ``failed`` is only included when its latest ``document_index`` job also
    failed. A parse failure has no such job and belongs to the batch retry path, not here.
    """
    documents = (
        (
            await session.execute(
                select(Document)
                .where(
                    Document.state.in_(("indexing", "failed")),
                    Document.deleted.is_(False),
                )
                .order_by(Document.updated_at)
            )
        )
        .scalars()
        .all()
    )
    jobs = await latest_index_jobs(session, {document.id for document in documents})
    now = utcnow()
    active: list[IndexingStatusItem] = []
    aborted: list[IndexingStatusItem] = []
    for document in documents:
        job = jobs.get(document.id)
        if document.state == "failed" and (job is None or job.state != "failed"):
            continue
        stale = bool(job is not None and index_job_is_stale(job, now=now))
        item = IndexingStatusItem(
            document_id=document.id,
            title=document.title,
            state=document.state,
            job_id=job.id if job else None,
            job_state=job.state if job else None,
            attempts=int(job.attempts or 0) if job else 0,
            error=dict(job.error) if job and job.error else None,
            started_at=job.started_at if job else None,
            updated_at=(
                (job.finished_at or job.started_at or job.created_at)
                if job
                else document.updated_at
            ),
            stale=stale,
        )
        if index_job_is_aborted(job, now=now):
            aborted.append(item)
        else:
            active.append(item)
    return IndexingStatusResponse(active=active, aborted=aborted)


def _record_recheck_summary(document: Document, summary: dict[str, int]) -> None:
    if not summary.get("skipped_budget"):
        return
    warnings = [dict(item) for item in (document.warnings or []) if isinstance(item, dict)]
    warnings = [item for item in warnings if item.get("code") != "budget_low"]
    warnings.append(
        {
            "code": "budget_low",
            "message": (
                f"{summary['skipped_budget']} affected claim(s) were not re-checked: the "
                "daily re-check budget is exhausted."
            ),
        }
    )
    document.warnings = warnings


async def enqueue_rechecks_for_document(
    session: AsyncSession,
    *,
    settings: Settings,
    publishers: PublisherRegistry,
    methodology: Methodology,
    document: Document,
    reason: str,
) -> dict[str, int]:
    """Queue re-checks for claims affected by an approval or withdrawal.

    Approval matches statements by domain tag; withdrawal matches results whose evidence
    references the document. The daily re-check budget is a hard cap; the return value
    reports how many were skipped for the editor instead of dropping them silently.
    """
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    used = int(
        (
            await session.execute(
                select(func.count(JobRow.id)).where(
                    JobRow.created_at >= today,
                    JobRow.payload["recheck"].astext == "true",
                )
            )
        ).scalar_one()
    )
    remaining = max(0, settings.recheck_daily_budget - used)
    candidates = (
        (
            await session.execute(
                select(Result)
                .where(
                    Result.deleted.is_(False),
                    Result.status == "complete",
                    Result.preliminary.is_(False),
                )
                .order_by(Result.created_at.desc())
                .limit(200)
            )
        )
        .scalars()
        .all()
    )
    claim_texts: set[str] = set()
    enqueued = 0
    skipped = 0
    for row in candidates:
        if reason == "withdrawal":
            related = any(
                str((item.get("provenance") or {}).get("document_id")) == document.id
                for item in (row.evidence or [])
                if isinstance(item, dict)
            )
        else:
            related = any(
                set(statement.get("domain_tags") or []) & set(document.domain_tags or [])
                for statement in (row.statements or [])
                if isinstance(statement, dict)
            )
        if not related:
            continue
        text = str((row.input or {}).get("text") or "").strip()
        normalized = text.casefold()
        if not text or normalized in claim_texts:
            continue
        claim_texts.add(normalized)
        if enqueued >= remaining:
            skipped += 1
            continue
        await create_check_job(
            session,
            settings=settings,
            publishers=publishers,
            methodology=methodology,
            text=text,
            user_id=row.user_id,
            response_language=row.response_language,
            turn_type=TurnType(row.turn_type),
            source_url=(row.input or {}).get("url"),
            source_file_name=(row.input or {}).get("file_name"),
            source_media_type=(row.input or {}).get("media_type"),
            source_size_bytes=(row.input or {}).get("size_bytes"),
            context=((row.input or {}).get("context") or {}).get("messages"),
            previous_result_id=row.id,
        )
        job = (
            await session.execute(select(JobRow).order_by(JobRow.created_at.desc()).limit(1))
        ).scalar_one()
        job.payload = {
            **(job.payload or {}),
            "recheck": True,
            "recheck_reason": reason,
            "recheck_document_id": document.id,
        }
        enqueued += 1
    return {"enqueued": enqueued, "skipped_budget": skipped}


async def withdraw_document_record(
    session: AsyncSession,
    *,
    document: Document,
    settings: Settings,
    lightrag: LightRAGClient,
    publishers: PublisherRegistry,
    methodology: Methodology,
    reason: str,
    actor_id: str | None = None,
) -> dict[str, int]:
    """Withdraw a document through the one path used by editors and by a peer tombstone.

    Approved content leaves LightRAG, the corpus version is refreshed and affected claims
    are re-checked within the daily budget. Provenance and historical results stay.
    """
    # Cancel pending index work first: a tombstone must not be consumed while a queued
    # index job could still publish the document later (H6). The cancellation and the
    # state change commit together, so the worker either claims the job before either
    # applies (the run-time guard catches it) or not at all.
    cancelled_jobs = await cancel_queued_index_jobs(
        session, document.id, reason=f"document_withdrawn: {reason}"
    )
    counts = {"enqueued": 0, "skipped_budget": 0}
    if document.state in {"approved", "indexing", "indexed"}:
        try:
            await lightrag.delete_by_file_source([f"{document.id}@v{document.version}"])
        except Exception as exc:
            raise AppError(502, "index_unavailable", "The document could not be removed.") from exc
        document.state = "withdrawn"
        instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
        if instance is not None:
            await update_corpus_version(session, instance)
        counts = await enqueue_rechecks_for_document(
            session,
            settings=settings,
            publishers=publishers,
            methodology=methodology,
            document=document,
            reason="withdrawal",
        )
        _record_recheck_summary(document, counts)
    else:
        document.state = "withdrawn"
    document.notes = reason
    document.updated_at = utcnow()
    await record_document_change(session, document=document, deleted=True)
    detail: dict[str, Any] = {"reason": reason, **counts}
    if cancelled_jobs:
        detail["cancelled_index_jobs"] = cancelled_jobs
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user" if actor_id else "peer",
            action="document_withdrawn",
            object_type="document",
            object_id=document.id,
            detail=detail,
            created_at=utcnow(),
        )
    )
    return counts


async def reopen_document(
    session: AsyncSession,
    *,
    document: Document,
    actor_id: str,
) -> None:
    """Return a withdrawn document to the unapproved review queue.

    The stored content and versions stay; only the approval outcome is cleared. The caller
    commits. Existing results and the withdrawal tombstone stay as they are.
    """
    previous_state = document.state
    previous_approved_at = document.approved_at
    previous_approved_by = document.approved_by
    document.state = "warning" if document.warnings else "ready"
    document.approved_at = None
    document.approved_by = None
    document.approval_method = None
    document.updated_at = utcnow()
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user",
            action="document_reopened",
            object_type="document",
            object_id=document.id,
            detail={
                "previous_state": previous_state,
                "state": document.state,
                "previous_approved_at": previous_approved_at.isoformat()
                if previous_approved_at is not None
                else None,
                "previous_approved_by": previous_approved_by,
            },
            created_at=utcnow(),
        )
    )


async def purge_withdrawn_document(
    session: AsyncSession,
    *,
    document: Document,
    actor_id: str,
    reason: str | None = None,
) -> None:
    """Permanently remove a withdrawn document and its content.

    The audit row and the federation change log stay: the log has no FK any more so a
    peer that has not synced yet still learns the withdrawal. Stored reports are never
    rewritten; their citations stay. The caller commits.
    """
    if document.state != "withdrawn":
        raise AppError(
            409, "invalid_state", "Only a withdrawn document can be deleted permanently."
        )
    if document.via_instance_id is not None:
        raise AppError(
            409,
            "invalid_state",
            "Imported documents cannot be purged; keep them withdrawn so a later "
            "peer update cannot re-import and auto-adopt them.",
        )
    await cancel_queued_index_jobs(session, document.id, reason="document_purged")
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user",
            action="document_purged",
            object_type="document",
            object_id=document.id,
            detail={
                "previous_state": document.state,
                "document_role": document.document_role,
                "reason": reason,
            },
            created_at=utcnow(),
        )
    )
    await session.delete(document)
    await session.flush()


async def reparse_document(
    session: AsyncSession,
    *,
    document: Document,
    version: DocumentVersion,
    settings: Settings,
    user_id: str | None = None,
    request_id: str | None = None,
    api_key_id: str | None = None,
) -> tuple[Document, DocumentVersion, list[DocumentWarning]]:
    """Create a new version from the stored original bytes; never overwrite history."""
    if not version.raw_bytes:
        raise ValueError("No raw content was stored for this document version.")
    parsed = read_file_bytes_with_meta(
        filename=version.file_path or document.title,
        content_type=version.raw_media_type or "application/octet-stream",
        data=version.raw_bytes,
        settings=settings,
    )
    text = parsed.text
    extraction = parsed.extraction
    media = (version.raw_media_type or "").split(";", 1)[0].strip().lower()
    is_pdf = media in {"application/pdf", "application/x-pdf"} or (
        version.file_path or ""
    ).lower().endswith(".pdf")
    if is_pdf:
        ocr = await ocr_scanned_pdf(
            version.raw_bytes,
            settings=settings,
            user_id=user_id,
            request_id=request_id,
            api_key_id=api_key_id,
        )
        text = "\n\n".join(part for part in [text, ocr.text] if part.strip())
        extraction = merge_ocr_extraction(extraction, ocr)
    text = text.strip()
    if not text:
        raise ValueError("The stored original produced no readable text.")
    warnings = _warnings(
        content=text,
        language=document.language,
        supported=settings.supported_languages,
        license_=document.license,
        quality=document.source_quality,
        duplicate_of=None,
    )
    ocr_warning = _ocr_warning(extraction)
    if ocr_warning is not None:
        warnings.append(ocr_warning)
    now = utcnow()
    new_version = DocumentVersion(
        id=new_id("ver"),
        document_id=document.id,
        version=document.version + 1,
        content_hash=sha256_text(text),
        content_md=text,
        file_path=version.file_path,
        raw_bytes=version.raw_bytes,
        raw_media_type=version.raw_media_type,
        extraction=extraction,
        size_bytes=version.size_bytes,
        created_at=now,
    )
    document.version = new_version.version
    document.content_hash = new_version.content_hash
    document.content_type = "text/markdown"
    document.state = "warning" if warnings else "ready"
    document.warnings = [item.model_dump(mode="json") for item in warnings]
    document.approved_by = None
    document.approved_at = None
    document.updated_at = now
    # A new version invalidates any queued index job: it was approved for the old text.
    await cancel_queued_index_jobs(session, document.id, reason="document_version_changed")
    if parsed.title and document.title in {"", "Untitled document", version.file_path}:
        document.title = parsed.title[:500]
    session.add(new_version)
    await session.flush()
    return document, new_version, warnings


async def retry_failed_document(
    session: AsyncSession,
    *,
    document: Document,
    version: DocumentVersion,
    settings: Settings,
) -> DocumentWarning | None:
    """Reparse the stored raw bytes of a failed document; return an error warning or None."""
    if not version.raw_bytes:
        return DocumentWarning(
            code="retry_unavailable",
            message=(
                "No content was stored, so there is nothing to retry. "
                "Submit the source again instead."
            ),
        )
    try:
        parsed = read_file_bytes_with_meta(
            filename=version.file_path or document.title,
            content_type=version.raw_media_type or "application/octet-stream",
            data=version.raw_bytes,
            settings=settings,
        )
        text = parsed.text
        title = parsed.title
        version.extraction = parsed.extraction
    except (ValueError, OSError, UrlFetchError) as exc:
        return DocumentWarning(code="parse_warning", message=str(exc)[:500])
    if not text.strip():
        return DocumentWarning(code="parse_warning", message="The retry produced no readable text.")
    document.content_hash = sha256_text(text)
    if title and document.title in {"", "Untitled document"}:
        document.title = title[:500]
    warnings = _warnings(
        content=text,
        language=document.language,
        supported=settings.supported_languages,
        license_=document.license,
        quality=document.source_quality,
        duplicate_of=None,
    )
    document.warnings = [item.model_dump(mode="json") for item in warnings]
    document.state = "warning" if warnings else "ready"
    document.updated_at = utcnow()
    version.content_md = text
    version.content_hash = document.content_hash
    version.size_bytes = len(version.raw_bytes)
    await session.flush()
    return None
