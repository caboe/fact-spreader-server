"""Batch document upload helpers (PROTOCOL §8.7).

A batch is a bracket around independent documents. ZIP entries are inspected before any
parse: absolute paths, parent traversal, symlinks and oversized entries are skipped while
safe entries continue. Failed entries remain visible as documents in state ``failed``.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import mimetypes
import zipfile
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import (
    BatchCounts,
    BatchFile,
    BatchInfo,
    DocumentMetadata,
    DocumentWarning,
)
from app.core.config import Settings
from app.core.ids import new_id, sha256_text, utcnow
from app.db.models import Document, DocumentBatch, DocumentVersion, Instance, UsageEvent
from app.services.documents import (
    document_to_api,
    extract_pdf_images,
    latest_version,
)
from app.services.pdf_ocr import pdf_page_count, pdf_page_texts, textless_page_numbers

logger = logging.getLogger(__name__)

MAX_FILES = 100
MAX_TOTAL_BYTES = 200_000_000


def sanitise_zip(data: bytes, settings: Settings) -> tuple[list[tuple[str, bytes, str]], list[str]]:
    files: list[tuple[str, bytes, str]] = []
    warnings: list[str] = []
    total = 0
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return [], ["zip_sanitized: the archive is not a valid ZIP file"]
    with archive:
        for info in archive.infolist():
            name = info.filename
            if info.is_dir():
                continue
            if name.startswith("/") or ".." in name.split("/") or "\\" in name:
                warnings.append(f"zip_sanitized: skipped unsafe path {name!r}")
                continue
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                warnings.append(f"zip_sanitized: skipped symlink {name!r}")
                continue
            if info.file_size > settings.upload_max_bytes:
                warnings.append(f"zip_sanitized: skipped oversized entry {name!r}")
                continue
            compressed_entry = max(1, info.compress_size)
            if info.file_size > compressed_entry * settings.zip_max_compression_ratio:
                warnings.append(f"zip_sanitized: skipped implausible compression {name!r}")
                continue
            try:
                # Read at most the entry cap, so a lying central directory cannot expand
                # an unbounded member (retest H5d).
                with archive.open(info) as member:
                    payload = member.read(settings.upload_max_bytes + 1)
            except (RuntimeError, zipfile.BadZipFile):
                warnings.append(f"zip_sanitized: could not read {name!r}")
                continue
            if len(payload) > settings.upload_max_bytes:
                warnings.append(f"zip_sanitized: skipped oversized entry {name!r}")
                continue
            total += len(payload)
            if total > MAX_TOTAL_BYTES or len(files) >= MAX_FILES:
                warnings.append("zip_sanitized: archive limits exceeded; remaining entries skipped")
                break
            media = mimetypes.guess_type(name)[0] or "application/octet-stream"
            files.append((name.rsplit("/", 1)[-1], payload, media))
    return files, warnings


async def create_batch(session: AsyncSession, *, user_id: str | None) -> DocumentBatch:
    now = utcnow()
    batch = DocumentBatch(
        id=new_id("bch"),
        state="processing",
        counts={},
        estimated_usd="0",
        submitted_by=user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(batch)
    await session.flush()
    return batch


async def record_failure(
    session: AsyncSession,
    *,
    batch: DocumentBatch,
    filename: str,
    reason: str,
    user_id: str | None,
    raw_bytes: bytes | None = None,
    raw_media_type: str | None = None,
) -> Document:
    now = utcnow()
    document = Document(
        id=new_id("doc"),
        title=filename[:500],
        publisher="Unknown",
        authors=[],
        publication_date=None,
        url=None,
        doi=None,
        dataset_id=None,
        source_quality="D",
        source_quality_basis={"source": "default_unknown"},
        domain_tags=[],
        language="en",
        license=None,
        redistribution="metadata_only",
        origin_instance_id="",
        origin_document_id="",
        content_hash=sha256_text(filename + reason),
        state="failed",
        version=1,
        content_type="text/plain",
        warnings=[{"code": "parse_warning", "message": reason[:500]}],
        figures=[],
        batch_id=batch.id,
        submitted_by=user_id,
        deleted=False,
        created_at=now,
        updated_at=now,
    )
    document.origin_instance_id = document.id
    document.origin_document_id = document.id
    version = DocumentVersion(
        id=new_id("ver"),
        document_id=document.id,
        version=1,
        content_hash=document.content_hash,
        content_md="",
        file_path=filename,
        raw_bytes=raw_bytes,
        raw_media_type=raw_media_type,
        size_bytes=0,
        created_at=now,
    )
    session.add_all([document, version])
    await session.flush()
    return document


CORPUS_STATES = frozenset({"approved", "indexing", "indexed"})
PENDING_STATES = frozenset({"received", "ready", "warning", "parsed"})


async def batch_counts(session: AsyncSession, batch_id: str) -> BatchCounts:
    rows = (
        await session.execute(
            select(Document.state, Document.approval_method).where(
                Document.batch_id == batch_id, Document.deleted.is_(False)
            )
        )
    ).all()
    return BatchCounts(
        total=len(rows),
        ready=sum(1 for state, _method in rows if state in {"ready", "parsed"}),
        warning=sum(1 for state, _method in rows if state == "warning"),
        duplicate=sum(1 for state, _method in rows if state == "duplicate"),
        failed=sum(1 for state, _method in rows if state == "failed"),
        approved=sum(1 for state, _method in rows if state in CORPUS_STATES),
        # The directly approved subset, not every approved document in the batch.
        direct_indexed=sum(
            1 for state, method in rows if state in CORPUS_STATES and method == "direct"
        ),
    )


async def batch_to_api(
    session: AsyncSession,
    batch: DocumentBatch,
    *,
    budget_remaining: float | None = None,
    warnings: list[str] | None = None,
) -> BatchInfo:
    documents = (
        (
            await session.execute(
                select(Document)
                .where(Document.batch_id == batch.id, Document.deleted.is_(False))
                .order_by(Document.created_at)
            )
        )
        .scalars()
        .all()
    )
    files: list[BatchFile] = []
    for document in documents:
        version = await latest_version(session, document)
        info = document_to_api(document, version=version, show_identity=True)
        files.append(
            BatchFile(
                document_id=document.id,
                filename=(version.file_path if version and version.file_path else document.title),
                state=document.state,
                warnings=info.warnings,
                duplicate_of=document.duplicate_of,
                direct_indexed=document.approval_method == "direct",
            )
        )
    counts = await batch_counts(session, batch.id)
    return BatchInfo(
        id=batch.id,
        state=batch.state,
        counts=counts,
        estimated_usd=float(batch.estimated_usd or 0),
        actual_usd=await batch_actual_usd(session, batch.id),
        budget_remaining_usd=budget_remaining,
        files=files,
        warnings=[DocumentWarning(code="zip_sanitized", message=item) for item in (warnings or [])],
        created_at=batch.created_at,
        updated_at=batch.updated_at,
    )


async def finalise_batch(session: AsyncSession, batch: DocumentBatch) -> None:
    """Set the batch state from its files: failed wins, pending keeps it open.

    Done means no file is pending and none failed; a duplicate or rejected file is
    settled, not pending. Ready is the open state while a file still waits for the
    editorial queue (PROTOCOL §8.7).
    """
    counts = await batch_counts(session, batch.id)
    states = set(
        (
            await session.execute(
                select(Document.state).where(
                    Document.batch_id == batch.id, Document.deleted.is_(False)
                )
            )
        )
        .scalars()
        .all()
    )
    batch.counts = counts.model_dump(mode="json")
    if counts.failed > 0:
        batch.state = "partial"
    elif states & PENDING_STATES:
        batch.state = "ready"
    else:
        batch.state = "done"
    batch.updated_at = utcnow()


def _sidecar_row_error(exc: ValueError | TypeError) -> str:
    detail = " ".join(str(exc).split())[:260] or type(exc).__name__
    return f"Metadata sidecar row was not applied: {detail}"[:450]


def parse_metadata_sidecar(
    data: bytes, filename: str
) -> tuple[dict[str, DocumentMetadata], dict[str, str]]:
    """Parse a JSON or CSV sidecar keyed by uploaded filename.

    Returns ``(overrides, row_errors)``. A row that fails validation is skipped and
    reported in ``row_errors`` by filename, so the caller can attach a per-file warning
    (and keep direct indexing from approving metadata the editor never confirmed).
    ``document_role`` is case-normalized before validation. The batch still processes
    every file.
    """
    text = data.decode("utf-8", errors="replace")
    result: dict[str, DocumentMetadata] = {}
    errors: dict[str, str] = {}
    try:
        if filename.lower().endswith(".json") or text.lstrip().startswith("{"):
            raw = json.loads(text)
            if not isinstance(raw, dict):
                return {}, {}
            for key, value in raw.items():
                if not isinstance(value, dict):
                    errors[str(key)] = "Metadata sidecar entry must be an object."
                    logger.warning("batch_metadata_sidecar_row_invalid")
                    continue
                row_value = dict(value)
                if isinstance(row_value.get("document_role"), str):
                    row_value["document_role"] = row_value["document_role"].strip().lower()
                try:
                    result[str(key)] = DocumentMetadata.model_validate(row_value)
                except (ValueError, TypeError) as exc:
                    # One bad row (for example an invalid url) must not discard the rows
                    # after it (retest low finding).
                    errors[str(key)] = _sidecar_row_error(exc)
                    logger.warning("batch_metadata_sidecar_row_invalid")
            return result, errors
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            name = str(row.get("filename") or row.get("file") or "").strip()
            if not name:
                continue
            payload: dict[str, Any] = {}
            for field in (
                "title",
                "publisher",
                "publication_date",
                "url",
                "doi",
                "dataset_id",
                "license",
                "redistribution",
                "language",
                "source_quality_override",
                "document_role",
            ):
                value = (row.get(field) or "").strip()
                if field == "document_role":
                    value = value.lower()
                if value:
                    payload[field] = value
            for field in ("authors", "domain_tags"):
                value = (row.get(field) or "").strip()
                if value:
                    payload[field] = [
                        item.strip() for item in value.replace("|", ";").split(";") if item.strip()
                    ]
            try:
                result[name] = DocumentMetadata.model_validate(payload)
            except (ValueError, TypeError) as exc:
                errors[name] = _sidecar_row_error(exc)
                logger.warning("batch_metadata_sidecar_row_invalid")
    except (ValueError, TypeError, json.JSONDecodeError, csv.Error):
        logger.warning("batch_metadata_sidecar_invalid")
    return result, errors


def estimate_batch_uploads(uploads: list[tuple[str, bytes, str]], settings: Settings) -> float:
    """Estimate vision and page costs before any parsing or model call."""
    estimated = 0.0
    for filename, data, media in uploads:
        is_pdf = media in {"application/pdf", "application/x-pdf"} or filename.lower().endswith(
            ".pdf"
        )
        if not is_pdf:
            continue
        page_count = pdf_page_count(data)
        if page_count is not None and page_count > settings.pdf_max_pages:
            # The parser will reject this document; do not spend time estimating it.
            continue
        page_texts = pdf_page_texts(data)
        pages = len(page_texts) if page_texts else max(1, len(data) // 100_000 + 1)
        images = len(extract_pdf_images(data))
        ocr_pages = 0
        if settings.pdf_ocr_enabled and settings.vision_enabled and page_texts:
            detected = textless_page_numbers(page_texts, min_chars=settings.pdf_ocr_min_chars)
            if detected and len(detected) * 5 >= len(page_texts) * 4:
                ocr_pages = min(len(detected), settings.pdf_ocr_max_pages)
        figure_calls = max(images - ocr_pages, 0)
        estimated += pages * 0.0001 + figure_calls * 0.00023 + ocr_pages * 0.003
    return round(estimated, 6)


async def budget_remaining(session: AsyncSession, settings: Settings) -> float:
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        return settings.monthly_budget_usd
    now = datetime.now().astimezone()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    spent = (
        await session.execute(
            select(func.coalesce(func.sum(UsageEvent.cost_usd), 0)).where(
                UsageEvent.created_at >= start
            )
        )
    ).scalar_one()
    return float(instance.monthly_budget_usd) - float(spent)


async def batch_actual_usd(session: AsyncSession, batch_id: str) -> float:
    spent = (
        await session.execute(
            select(func.coalesce(func.sum(UsageEvent.cost_usd), 0)).where(
                UsageEvent.request_id == batch_id
            )
        )
    ).scalar_one()
    return round(float(spent), 6)
