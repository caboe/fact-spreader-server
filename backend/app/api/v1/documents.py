"""Document submission, review and indexing (PROTOCOL §8)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from app.contracts.api import (
    ApprovalRequest,
    BatchActionRequest,
    BatchEstimateFile,
    BatchEstimateResponse,
    BatchRejectRequest,
    BatchResponse,
    BatchRetryRequest,
    BatchSubmitRequest,
    BulkActionList,
    BulkActionPreviewRequest,
    BulkActionView,
    BulkDeleteRequest,
    BulkDeleteResponse,
    BulkQualityRequest,
    BulkQualityResponse,
    DirectIndexDecision,
    DocumentInfo,
    DocumentMetadata,
    DocumentQualityRequest,
    DocumentRoleRequest,
    DocumentSubmitRequest,
    DocumentSubmitResponse,
    DocumentWarning,
    FigureUpdateRequest,
    IndexingStatusResponse,
    Job,
    PurgeRequest,
    RejectRequest,
    ReviewQueueFilters,
    ReviewQueueResponse,
    ReviewQueueSort,
    SortDirection,
    WithdrawRequest,
)
from app.core.errors import AppError
from app.core.ids import new_id, normalize_text, utcnow
from app.db.models import AuditLog, Document, DocumentBatch, DocumentVersion, Instance, User
from app.db.models import Job as JobRow
from app.db.session import get_session
from app.llm.client import LLMClient, LLMError
from app.services import direct_index
from app.services.auth import Principal, require_permission
from app.services.batches import (
    batch_to_api,
    budget_remaining,
    create_batch,
    estimate_batch_uploads,
    finalise_batch,
    parse_metadata_sidecar,
    record_failure,
    sanitise_zip,
)
from app.services.bulk_actions import (
    dismiss_bulk_action,
    get_bulk_action,
    list_bulk_actions,
    preview_bulk_action,
    retry_bulk_action,
    start_bulk_action,
)
from app.services.documents import (
    apply_bulk_delete,
    apply_bulk_quality,
    apply_source_quality,
    cancel_queued_index_jobs,
    change_document_role,
    create_document,
    document_is_deletable,
    document_to_api,
    index_job_is_aborted,
    indexing_status,
    latest_index_job,
    latest_version,
    parse_pdf_assets,
    purge_withdrawn_document,
    queue_review_counts,
    reopen_document,
    reparse_document,
    retry_failed_document,
    review_queue_ordering,
    review_queue_statement,
    review_queue_total,
    update_corpus_version,
    url_document_content_with_meta,
    withdraw_document_record,
)
from app.services.documents import (
    latest_version as _latest_version,
)
from app.services.federation.changes import record_document_change
from app.services.four_eyes import effective_four_eyes
from app.services.image_input import extract_image_text, prepare_image
from app.services.input_reader import (
    UrlFetchError,
    UrlSafetyError,
    fetch_readable,
    read_file_bytes_with_meta,
)
from app.services.limits import enforce_limits
from app.services.pdf_ocr import merge_ocr_extraction
from app.services.setup import setup_gate_dependency

# Every document route waits for the first-run setup (D140): before the setup is complete no
# document may be submitted, approved or indexed, because indexing needs the embedding alias.
router = APIRouter(
    prefix="/v1",
    tags=["documents"],
    dependencies=[Depends(setup_gate_dependency)],
)
Submit = Annotated[Principal, Depends(require_permission("documents:submit"))]
Review = Annotated[Principal, Depends(require_permission("documents:review"))]


def _can_see(document: Document, principal: Principal) -> bool:
    return (
        principal.has("documents:review")
        or principal.has("quality:read")
        or document.submitted_by == principal.user_id
    )


async def _load(session: AsyncSession, document_id: str) -> Document:
    document = await session.get(Document, document_id)
    if document is None or document.deleted:
        raise AppError(404, "not_found", "The document does not exist.")
    return document


async def _api(session: AsyncSession, document: Document, principal: Principal) -> DocumentInfo:
    version = await latest_version(session, document)
    return document_to_api(document, version=version, show_identity=_can_see(document, principal))


async def _maybe_approve_directly(
    session: AsyncSession,
    *,
    document: Document,
    warning_codes: list[str],
    duplicate_of: str | None,
    license_confirmed: bool,
    force: bool,
    submitter: User,
    instance: Instance,
    four_eyes_enabled: bool,
    batch: bool = False,
) -> str | None:
    """Apply the direct decision to a freshly created document and return its reason.

    The caller commits the document, the parse job, the optional index job and the audit
    row together. A reason that is not None means the document stays in the editorial
    queue; the upload itself is never rejected by this decision.
    """
    reason = direct_index.direct_index_reason(
        mode_enabled=bool(instance.direct_index_enabled),
        four_eyes=four_eyes_enabled,
        user_allowed=bool(submitter.direct_index_allowed),
        user_totp_enabled=bool(submitter.totp_enabled),
        license_confirmed=license_confirmed,
        force=force,
        document_state=document.state,
        duplicate_of=duplicate_of,
        source_quality_basis=document.source_quality_basis,
        warning_codes=warning_codes,
    )
    if reason is None:
        await direct_index.apply_direct_approval(
            session,
            document=document,
            user=submitter,
            instance=instance,
            warning_codes=warning_codes,
            batch=batch,
        )
    return reason


@router.post("/documents", status_code=202, response_model=DocumentSubmitResponse)
async def submit_document(
    request: Request,
    principal: Submit,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentSubmitResponse:
    content_type = request.headers.get("content-type", "")
    is_multipart = content_type.startswith("multipart/form-data")
    upload_name: str | None = None
    figures: list[dict[str, Any]] = []
    file_text: str | None = None
    raw_bytes: bytes | None = None
    raw_media_type: str | None = None
    extraction: dict[str, Any] = {}
    try:
        if is_multipart:
            form = await request.form()
            payload_part = form.get("payload")
            if not isinstance(payload_part, str):
                raise AppError(422, "invalid_input", "A multipart document needs a payload.")
            body = DocumentSubmitRequest.model_validate_json(payload_part)
            file_part = None
            for key, value in form.multi_items():
                if key == "file" and isinstance(value, UploadFile):
                    file_part = value
                    break
            if file_part is None:
                raise AppError(422, "invalid_input", "A multipart document needs one file.")
            filename = getattr(file_part, "filename", None) or "upload"
            media = getattr(file_part, "content_type", None) or "application/octet-stream"
            try:
                data = await file_part.read()
            finally:
                await file_part.close()
            raw_bytes = data
            raw_media_type = media
            settings = request.app.state.settings
            if len(data) > settings.upload_max_bytes:
                raise AppError(413, "payload_too_large", "The uploaded file is too large.")
            if media.startswith("image/") or filename.rsplit(".", 1)[-1].lower() in {
                "png",
                "jpg",
                "jpeg",
                "webp",
                "gif",
            }:
                prepared = prepare_image(data, media, settings)
                try:
                    vision = await extract_image_text(
                        LLMClient(
                            settings,
                            consumer="vision",
                            api_key_id=principal.api_key_id,
                        ),
                        prepared,
                        user_id=principal.user_id,
                    )
                except LLMError as exc:
                    raise AppError(502, exc.code, exc.detail) from exc
                file_text = f"# {filename}\n\n{vision.description}\n\n{vision.text}"
                extraction = {"engine": "vision"}
                figures.append(
                    {
                        "id": new_id("fig"),
                        "page": None,
                        "number": None,
                        "caption": filename,
                        "description": vision.description,
                        "description_source": "vision",
                        "description_model_id": "fs-vision",
                        "editor_checked": False,
                        "created_at": utcnow().isoformat(),
                    }
                )
            else:
                parsed = read_file_bytes_with_meta(
                    filename=filename, content_type=media, data=data, settings=settings
                )
                file_text = parsed.text
                extraction = parsed.extraction
                if body.metadata.title is None and parsed.title:
                    body.metadata.title = parsed.title
                if media in {"application/pdf", "application/x-pdf"} or filename.lower().endswith(
                    ".pdf"
                ):
                    tables, pdf_figures, sections, _pages, ocr = await parse_pdf_assets(
                        data,
                        settings=settings,
                        user_id=principal.user_id,
                        api_key_id=principal.api_key_id,
                    )
                    figures.extend(pdf_figures)
                    parts = [file_text, tables, *sections]
                    file_text = "\n\n".join(part for part in parts if part.strip())
                    extraction = merge_ocr_extraction(extraction, ocr)
                    extraction = {
                        **extraction,
                        "pages": _pages,
                        "tables": 1 if tables.strip() else 0,
                        "figures": len(pdf_figures),
                    }
            upload_name = filename
            upload_size = len(data)
        else:
            body = DocumentSubmitRequest.model_validate(await request.json())
            upload_size = len((body.input.text or "").encode())
        if file_text is not None:
            body.input.text = file_text
    except ValidationError as exc:
        raise AppError(
            422, "validation_error", str(exc.errors()[0].get("msg", "invalid body"))
        ) from exc

    settings = request.app.state.settings
    metadata = body.metadata
    source_url: str | None = None
    page_title: str | None = None
    if body.input.type == "url":
        if not body.input.url:
            raise AppError(422, "invalid_input", "A URL document requires a url.")
        try:
            page = await fetch_readable(
                body.input.url,
                settings,
                user_id=principal.user_id,
                api_key_id=principal.api_key_id,
            )
        except UrlSafetyError as exc:
            raise AppError(422, "unsafe_url", str(exc)) from exc
        except UrlFetchError as exc:
            raise AppError(502, "url_fetch_failed", str(exc)) from exc
        content, content_type, extraction = await url_document_content_with_meta(
            page, settings=settings
        )
        source_url = page.url
        page_title = page.title
        size = page.size_bytes
        raw_bytes = page.raw_bytes
        raw_media_type = page.content_type
    else:
        content = normalize_text(body.input.text or "")
        size = upload_size
        content_type = "text/markdown" if is_multipart else "text/plain"
        if not is_multipart:
            extraction = {"engine": "text"}
    if not content.strip():
        raise AppError(422, "empty_input", "The document has no readable text.")
    await enforce_limits(
        session,
        settings,
        principal,
        text_chars=len(content),
        file_bytes=size or len(content.encode()),
    )
    decision = request.app.state.language.resolve(content[:4000], None)
    if metadata.title is None:
        metadata.title = page_title or upload_name or (source_url or "Submitted document")
    instance = (await session.execute(select(Instance).limit(1))).scalar_one()
    try:
        document, version, warnings, duplicate_of, estimate = await create_document(
            session,
            settings=settings,
            publishers=request.app.state.publishers,
            instance=instance,
            user_id=principal.user_id,
            content=content,
            content_type=content_type,
            size_bytes=size or len(content.encode()),
            metadata=metadata,
            detected_language=decision.detected,
            unsupported_language=decision.unsupported,
            source_url=source_url,
            figures=figures,
            force=body.force,
            source_name=upload_name or source_url,
            raw_bytes=raw_bytes,
            raw_media_type=raw_media_type,
            extraction=extraction,
        )
    except ValueError as exc:
        raise AppError(422, "invalid_input", str(exc)) from exc
    four_eyes = await effective_four_eyes(session, settings)
    submitter = await session.get(User, principal.user_id)
    if submitter is None:
        raise AppError(401, "authentication_required", "The submitting account no longer exists.")
    warning_codes = [warning.code for warning in warnings]
    # The decision only applies when the mode, account, TOTP and content checks all pass;
    # a refusal leaves the document in the editorial queue (PROTOCOL §8.5).
    reason = await _maybe_approve_directly(
        session,
        document=document,
        warning_codes=warning_codes,
        duplicate_of=duplicate_of,
        license_confirmed=body.license_confirmed,
        force=body.force,
        submitter=submitter,
        instance=instance,
        four_eyes_enabled=four_eyes.enabled,
    )
    decision = DirectIndexDecision(applied=reason is None, reason=reason)
    now = utcnow()
    job = JobRow(
        id=new_id("job"),
        kind="document_parse",
        state="done",
        payload={"document_id": document.id, "version": version.version},
        progress=1.0,
        user_id=principal.user_id,
        created_at=now,
        started_at=now,
        finished_at=now,
    )
    session.add(job)
    await session.commit()
    info = await _api(session, document, principal)
    api_job = Job(
        id=job.id,
        kind=job.kind,
        state=job.state,
        progress=1.0,
        created_at=now,
        started_at=now,
        finished_at=now,
        events_url=f"/v1/factcheck/{job.id}/events",
    )
    return DocumentSubmitResponse(
        document=info,
        job=api_job,
        estimate=estimate,
        duplicate_of=duplicate_of,
        direct_index=decision,
    )


@router.get("/documents/{document_id}", response_model=DocumentInfo)
async def get_document(
    document_id: str,
    principal: Annotated[Principal, Depends(require_permission("documents:submit"))],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentInfo:
    document = await _load(session, document_id)
    if not _can_see(document, principal):
        raise AppError(404, "not_found", "The document does not exist.")
    return await _api(session, document, principal)


@router.patch("/documents/{document_id}", response_model=DocumentInfo)
async def update_document_quality(
    document_id: str,
    body: DocumentQualityRequest,
    request: Request,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentInfo:
    document = await _load(session, document_id)
    if document.state not in {"approved", "indexing", "indexed"}:
        raise AppError(
            409,
            "invalid_state",
            "Only an approved or indexed document can change its source quality.",
        )
    previous = apply_source_quality(
        document,
        body.source_quality,
        actor_id=principal.user_id,
        list_version=request.app.state.publishers.version,
    )
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="document_quality_changed",
            object_type="document",
            object_id=document.id,
            detail={
                "source_quality": body.source_quality,
                "previous_source_quality": previous,
                "note": body.note,
            },
            created_at=utcnow(),
        )
    )
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is not None:
        await update_corpus_version(session, instance)
    await session.commit()
    return await _api(session, document, principal)


@router.patch("/documents/{document_id}/role", response_model=DocumentInfo)
async def update_document_role(
    document_id: str,
    body: DocumentRoleRequest,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentInfo:
    """Change a document's evidence/interpretation role; audited like source quality."""
    document = await _load(session, document_id)
    await change_document_role(
        session,
        document,
        body.document_role,
        actor_id=principal.user_id,
        note=body.note,
    )
    await session.commit()
    return await _api(session, document, principal)


@router.post("/documents/bulk/previews", response_model=BulkActionView, status_code=201)
async def create_bulk_action_preview(
    body: BulkActionPreviewRequest,
    request: Request,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BulkActionView:
    """Freeze a selection for review; this changes no document and writes no audit."""
    return await preview_bulk_action(
        session,
        actor_id=principal.user_id,
        list_version=request.app.state.publishers.version,
        request=body,
    )


@router.get("/documents/bulk/actions", response_model=BulkActionList)
async def get_bulk_actions(
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BulkActionList:
    """The caller's queued, running, paused or failed actions (PROTOCOL §8.8)."""
    return BulkActionList(data=await list_bulk_actions(session, actor_id=principal.user_id))


@router.get("/documents/bulk/actions/{action_id}", response_model=BulkActionView)
async def read_bulk_action(
    action_id: str,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BulkActionView:
    return await get_bulk_action(session, action_id=action_id, actor_id=principal.user_id)


@router.post("/documents/bulk/actions/{action_id}/start", response_model=BulkActionView)
async def start_bulk_action_route(
    action_id: str,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BulkActionView:
    return await start_bulk_action(session, action_id=action_id, actor_id=principal.user_id)


@router.post("/documents/bulk/actions/{action_id}/retry", response_model=BulkActionView)
async def retry_bulk_action_route(
    action_id: str,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BulkActionView:
    return await retry_bulk_action(session, action_id=action_id, actor_id=principal.user_id)


@router.post("/documents/bulk/actions/{action_id}/dismiss", response_model=BulkActionView)
async def dismiss_bulk_action_route(
    action_id: str,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BulkActionView:
    return await dismiss_bulk_action(session, action_id=action_id, actor_id=principal.user_id)


@router.post("/documents/quality", response_model=BulkQualityResponse)
async def update_documents_quality(
    body: BulkQualityRequest,
    request: Request,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BulkQualityResponse:
    return await apply_bulk_quality(
        session,
        selector=body,
        actor_id=principal.user_id,
        list_version=request.app.state.publishers.version,
    )


@router.post("/documents/delete", response_model=BulkDeleteResponse)
async def delete_documents_bulk(
    body: BulkDeleteRequest,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BulkDeleteResponse:
    return await apply_bulk_delete(session, selector=body, actor_id=principal.user_id)


@router.get(
    "/documents/{document_id}/content",
    responses={200: {"content": {"text/markdown": {}}}},
)
async def get_content(
    document_id: str,
    principal: Annotated[Principal, Depends(require_permission("documents:submit"))],
    session: Annotated[AsyncSession, Depends(get_session)],
    version: int | None = None,
) -> Response:
    document = await _load(session, document_id)
    if not _can_see(document, principal):
        raise AppError(404, "not_found", "The document does not exist.")
    if version is None:
        row = await latest_version(session, document)
    else:
        row = (
            await session.execute(
                select(DocumentVersion).where(
                    DocumentVersion.document_id == document.id,
                    DocumentVersion.version == version,
                )
            )
        ).scalar_one_or_none()
    if row is None:
        raise AppError(404, "not_found", "The document version does not exist.")
    return Response(
        content=row.content_md,
        media_type="text/markdown",
        headers={
            "ETag": f'"{row.content_hash}"',
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.post("/documents/{document_id}/reparse", response_model=DocumentInfo)
async def reparse_document_endpoint(
    document_id: str,
    request: Request,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentInfo:
    document = await _load(session, document_id)
    if document.state in {"approved", "indexing", "indexed"}:
        raise AppError(
            409,
            "invalid_state",
            "Withdraw the document before reparsing it; approved content must not change in place.",
        )
    if document.state not in {"ready", "warning", "parsed", "withdrawn"}:
        raise AppError(
            409,
            "invalid_state",
            "Only a ready, warning, parsed or withdrawn document can be reparsed.",
        )
    version = await latest_version(session, document)
    if version is None or not version.raw_bytes:
        raise AppError(
            409,
            "reparse_unavailable",
            "No stored original bytes are available for this document version.",
        )
    try:
        document, new_version, _warnings = await reparse_document(
            session,
            document=document,
            version=version,
            settings=request.app.state.settings,
            user_id=principal.user_id,
            api_key_id=principal.api_key_id,
        )
    except ValueError as exc:
        raise AppError(422, "reparse_failed", str(exc)) from exc
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="document_reparsed",
            object_type="document",
            object_id=document.id,
            detail={
                "version": new_version.version,
                "engine": (new_version.extraction or {}).get("engine"),
            },
            created_at=utcnow(),
        )
    )
    await session.commit()
    return await _api(session, document, principal)


@router.post("/documents/{document_id}/approve", response_model=DocumentInfo)
async def approve_document(
    document_id: str,
    body: ApprovalRequest,
    request: Request,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentInfo:
    document = await _load(session, document_id)
    version = await latest_version(session, document)
    if version is None or not version.content_md.strip():
        # A metadata-only import is provenance, not a document: there is nothing to index.
        raise AppError(
            409,
            "no_content",
            "The document has no text to approve; it arrived as metadata only.",
        )
    if document.state not in {"ready", "warning", "parsed"}:
        raise AppError(409, "invalid_state", "The document cannot be approved in this state.")
    if not body.license_confirmed:
        raise AppError(422, "license_not_confirmed", "The license must be confirmed.")
    four_eyes = await effective_four_eyes(session, request.app.state.settings)
    if four_eyes.enabled and document.submitted_by == principal.user_id:
        raise AppError(403, "four_eyes_required", "A second reviewer must approve this document.")
    if body.document_role is not None:
        await change_document_role(
            session,
            document,
            body.document_role,
            actor_id=principal.user_id,
            note=body.note,
        )
    now = utcnow()
    previous_quality = apply_source_quality(
        document,
        body.source_quality,
        actor_id=principal.user_id,
        list_version=request.app.state.publishers.version,
    )
    document.state = "approved"
    document.approved_by = principal.user_id
    document.approved_at = now
    document.redistribution = body.redistribution
    document.notes = body.note
    document.updated_at = now
    await record_document_change(session, document=document)
    job = JobRow(
        id=new_id("job"),
        kind="document_index",
        state="queued",
        payload={"document_id": document.id, "version": document.version},
        progress=0.0,
        user_id=principal.user_id,
        created_at=now,
    )
    session.add(job)
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="document_approved",
            object_type="document",
            object_id=document.id,
            detail={
                "redistribution": body.redistribution,
                "source_quality": body.source_quality,
                "previous_source_quality": previous_quality,
                "document_role": document.document_role,
                "note": body.note,
            },
            created_at=now,
        )
    )
    await session.commit()
    return await _api(session, document, principal)


@router.post("/documents/{document_id}/reject", response_model=DocumentInfo)
async def reject_document(
    document_id: str,
    body: RejectRequest,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentInfo:
    document = await _load(session, document_id)
    if document.state not in {"received", "ready", "warning", "parsed", "approved"}:
        raise AppError(409, "invalid_state", "The document cannot be rejected in this state.")
    now = utcnow()
    previous_state = document.state
    document.state = "rejected"
    document.notes = body.reason
    document.updated_at = now
    if previous_state in {"approved", "indexing", "indexed"}:
        # A rejected approved document must leave the peers' corpora too; without this
        # tombstone a peer keeps serving it as evidence (retest H6).
        await record_document_change(session, document=document, deleted=True)
    # Rejection may follow an approval whose index job is still queued; that job must not
    # publish the document later (H6).
    cancelled_jobs = await cancel_queued_index_jobs(
        session, document.id, reason="document_rejected"
    )
    detail: dict[str, Any] = {"reason": body.reason}
    if cancelled_jobs:
        detail["cancelled_index_jobs"] = cancelled_jobs
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="document_rejected",
            object_type="document",
            object_id=document.id,
            detail=detail,
            created_at=now,
        )
    )
    await session.commit()
    return await _api(session, document, principal)


@router.post("/documents/{document_id}/withdraw", response_model=DocumentInfo)
async def withdraw_document(
    document_id: str,
    body: WithdrawRequest,
    request: Request,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentInfo:
    document = await _load(session, document_id)
    if document.state not in {"approved", "indexing", "indexed"}:
        raise AppError(409, "invalid_state", "Only an approved document can be withdrawn.")
    await withdraw_document_record(
        session,
        document=document,
        settings=request.app.state.settings,
        lightrag=request.app.state.lightrag,
        publishers=request.app.state.publishers,
        methodology=request.app.state.methodology,
        reason=body.reason,
        actor_id=principal.user_id,
    )
    await session.commit()
    return await _api(session, document, principal)


@router.post("/documents/{document_id}/reopen", response_model=DocumentInfo)
async def reopen_document_endpoint(
    document_id: str,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentInfo:
    """Return a withdrawn document to the unapproved queue for a fresh decision."""
    document = await _load(session, document_id)
    if document.state != "withdrawn":
        raise AppError(409, "invalid_state", "Only a withdrawn document can be reopened.")
    await reopen_document(session, document=document, actor_id=principal.user_id)
    await session.commit()
    return await _api(session, document, principal)


@router.post("/documents/{document_id}/purge", status_code=204)
async def purge_document_endpoint(
    document_id: str,
    body: PurgeRequest,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Permanently delete a withdrawn document after its content leaves the corpus."""
    document = await _load(session, document_id)
    await purge_withdrawn_document(
        session,
        document=document,
        actor_id=principal.user_id,
        reason=body.reason,
    )
    await session.commit()


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(
    document_id: str,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Soft-delete a submission that has not entered the corpus (PROTOCOL §8.9).

    The normal case is a detected duplicate: the original stays, the redundant row goes.
    Once approval has started the indexing pipeline the row may be citable, so it is
    refused here and must be withdrawn instead. The row is kept with ``deleted = true``
    so the audit trail and the stored original bytes survive, and its content hash no
    longer blocks a later submission of the same content.
    """
    document = await _load(session, document_id)
    if not document_is_deletable(document):
        raise AppError(
            409,
            "invalid_state",
            "The document has entered the corpus. Withdraw it instead of deleting it.",
        )
    now = utcnow()
    previous_state = document.state
    document.deleted = True
    document.updated_at = now
    # A deleted submission must never be indexed, even if a stale job was still queued.
    cancelled_jobs = await cancel_queued_index_jobs(session, document.id, reason="document_deleted")
    if document.approved_at is not None:
        await record_document_change(session, document=document, deleted=True)
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="document_deleted",
            object_type="document",
            object_id=document.id,
            detail={
                "state": previous_state,
                "duplicate_of": document.duplicate_of,
                "batch_id": document.batch_id,
                "cancelled_index_jobs": cancelled_jobs,
            },
            created_at=now,
        )
    )
    await session.commit()


@router.put("/documents/{document_id}/figures/{figure_id}", response_model=DocumentInfo)
async def update_figure(
    document_id: str,
    figure_id: str,
    body: FigureUpdateRequest,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentInfo:
    document = await _load(session, document_id)
    figures = [dict(item) for item in (document.figures or []) if isinstance(item, dict)]
    found = False
    for figure in figures:
        if figure.get("id") == figure_id:
            figure["description"] = body.description
            figure["editor_checked"] = True
            figure["editor_checked_by"] = principal.user_id
            found = True
            break
    if not found:
        raise AppError(404, "not_found", "The figure does not exist.")
    document.figures = figures
    document.updated_at = utcnow()
    await session.commit()
    return await _api(session, document, principal)


@router.get("/review/indexing", response_model=IndexingStatusResponse)
async def review_indexing(
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> IndexingStatusResponse:
    return await indexing_status(session)


@router.post("/documents/{document_id}/restart-index", response_model=DocumentInfo)
async def restart_document_index(
    document_id: str,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentInfo:
    document = await _load(session, document_id)
    if document.state not in {"indexing", "failed"}:
        raise AppError(
            409,
            "invalid_state",
            "Only an indexing document or a failed index job can be restarted.",
        )
    previous = await latest_index_job(session, document.id)
    now = utcnow()
    if document.state == "failed" and (previous is None or previous.state != "failed"):
        raise AppError(
            409,
            "invalid_state",
            "Only a failed index job can be restarted for this document.",
        )
    if previous is not None and not index_job_is_aborted(previous, now=now):
        raise AppError(
            409,
            "index_job_active",
            "An indexing job is still active for this document.",
        )
    version = await latest_version(session, document)
    if version is None:
        raise AppError(409, "not_indexable", "The document has no stored version.")
    document.state = "approved"
    document.updated_at = now
    session.add(
        JobRow(
            id=new_id("job"),
            kind="document_index",
            state="queued",
            payload={
                "document_id": document.id,
                "version": version.version,
                "clean_before_insert": True,
                "restarted_from": previous.id if previous else None,
            },
            progress=0.0,
            user_id=principal.user_id,
            created_at=now,
        )
    )
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=principal.user_id,
            actor_type="user",
            action="document_index_restarted",
            object_type="document",
            object_id=document.id,
            detail={
                "previous_job_id": previous.id if previous else None,
                "previous_job_state": previous.state if previous else None,
            },
            created_at=now,
        )
    )
    await session.commit()
    return await _api(session, document, principal)


@router.get("/review/queue", response_model=ReviewQueueResponse)
async def review_queue(
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
    filters: Annotated[ReviewQueueFilters, Query()],
    limit: int = Query(default=100, ge=1, le=200),
    sort: ReviewQueueSort = "created_at",
    direction: SortDirection = "asc",
) -> ReviewQueueResponse:
    statement = review_queue_statement(filters)
    total = await review_queue_total(session, filters)
    rows = (
        (
            await session.execute(
                statement.order_by(*review_queue_ordering(sort, direction)).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    data = [await _api(session, row, principal) for row in rows]
    counts = await queue_review_counts(session)
    return ReviewQueueResponse(
        data=data,
        counts=counts,
        total=total,
        returned=len(data),
        has_more=len(data) < total,
    )


@router.post("/documents/batches", status_code=202, response_model=BatchResponse)
async def submit_batch(
    request: Request,
    principal: Submit,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BatchResponse:
    content_type = request.headers.get("content-type", "")
    if not content_type.startswith("multipart/form-data"):
        raise AppError(422, "invalid_input", "A batch upload must be multipart.")
    form = await request.form()
    payload_part = form.get("payload")
    payload_raw = payload_part if isinstance(payload_part, str) else "{}"
    try:
        body = BatchSubmitRequest.model_validate_json(payload_raw)
    except ValueError as exc:
        raise AppError(422, "validation_error", "The batch payload is invalid.") from exc
    settings = request.app.state.settings

    uploads: list[tuple[str, bytes, str]] = []
    for key, value in form.multi_items():
        if key in {"files", "file"} and isinstance(value, UploadFile):
            data = await value.read()
            await value.close()
            uploads.append(
                (value.filename or "upload", data, value.content_type or "application/octet-stream")
            )
    sidecar_overrides: dict[str, DocumentMetadata] = {}
    sidecar_errors: dict[str, str] = {}
    metadata_file = form.get("metadata_file")
    if isinstance(metadata_file, UploadFile):
        sidecar_data = await metadata_file.read()
        await metadata_file.close()
        sidecar_overrides, sidecar_errors = parse_metadata_sidecar(
            sidecar_data, metadata_file.filename or "metadata.csv"
        )
    body.overrides = {**body.overrides, **sidecar_overrides}
    zip_warnings: list[str] = []
    archive = form.get("archive")
    if isinstance(archive, UploadFile):
        zip_data = await archive.read()
        await archive.close()
        zipped, zip_warnings = sanitise_zip(zip_data, settings)
        uploads.extend(zipped)
    if len(uploads) + len(body.urls) > 100:
        raise AppError(413, "payload_too_large", "A batch accepts at most 100 files.")
    total = sum(len(data) for _, data, _ in uploads)
    if total > 200_000_000:
        raise AppError(413, "payload_too_large", "The batch exceeds the total size limit.")

    await enforce_limits(
        session,
        settings,
        principal,
        file_bytes=sum(len(data) for _, data, _ in uploads),
        batch_files=len(uploads) + len(body.urls),
    )
    estimate = estimate_batch_uploads(uploads, settings)
    remaining_budget = await budget_remaining(session, settings)
    if estimate > remaining_budget and not body.accept_estimate:
        raise AppError(
            429,
            "budget_exceeded",
            "The batch estimate exceeds the remaining budget; confirm with accept_estimate.",
        )
    batch = await create_batch(session, user_id=principal.user_id)
    batch.estimated_usd = str(estimate)
    instance = (await session.execute(select(Instance).limit(1))).scalar_one()
    four_eyes = await effective_four_eyes(session, settings)
    submitter = await session.get(User, principal.user_id)
    if submitter is None:
        raise AppError(401, "authentication_required", "The submitting account no longer exists.")
    for filename, data, media in uploads:
        override = body.overrides.get(filename)
        metadata = body.metadata.model_copy(deep=True)
        if override is not None:
            merged = body.metadata.model_dump()
            merged.update(override.model_dump(exclude_unset=True, exclude_none=True))
            metadata = DocumentMetadata.model_validate(merged)
        if len(data) > settings.upload_max_bytes:
            await record_failure(
                session,
                batch=batch,
                filename=filename,
                reason="payload_too_large",
                user_id=principal.user_id,
                raw_bytes=data,
                raw_media_type=media,
            )
            continue
        if media.startswith("image/"):
            await record_failure(
                session,
                batch=batch,
                filename=filename,
                reason="image documents are not supported in a batch yet",
                user_id=principal.user_id,
                raw_bytes=data,
                raw_media_type=media,
            )
            continue
        try:
            parsed = read_file_bytes_with_meta(
                filename=filename, content_type=media, data=data, settings=settings
            )
            text = parsed.text
            extraction = parsed.extraction
        except (UrlFetchError, ValueError) as exc:
            await record_failure(
                session,
                batch=batch,
                filename=filename,
                reason=str(exc),
                user_id=principal.user_id,
                raw_bytes=data,
                raw_media_type=media,
            )
            continue
        if metadata.title is None and parsed.title:
            metadata.title = parsed.title
        elif metadata.title is None:
            metadata.title = filename
        figures: list[dict[str, Any]] = []
        if media in {"application/pdf", "application/x-pdf"} or filename.lower().endswith(".pdf"):
            tables, figures, sections, _pages, ocr = await parse_pdf_assets(
                data,
                settings=settings,
                user_id=principal.user_id,
                request_id=batch.id,
                api_key_id=principal.api_key_id,
            )
            text = "\n\n".join(part for part in [text, tables, *sections] if part.strip())
            extraction = merge_ocr_extraction(extraction, ocr)
            extraction = {
                **extraction,
                "pages": _pages,
                "tables": 1 if tables.strip() else 0,
                "figures": len(figures),
            }
        if not text.strip():
            await record_failure(
                session,
                batch=batch,
                filename=filename,
                reason="empty_input",
                user_id=principal.user_id,
                raw_bytes=data,
                raw_media_type=media,
            )
            continue
        decision = request.app.state.language.resolve(text[:4000], None)
        try:
            document, _version, warnings, duplicate_of, _document_estimate = await create_document(
                session,
                settings=settings,
                publishers=request.app.state.publishers,
                instance=instance,
                user_id=principal.user_id,
                content=text,
                content_type="text/markdown",
                size_bytes=len(data),
                metadata=metadata,
                detected_language=decision.detected,
                unsupported_language=decision.unsupported,
                source_url=None,
                figures=figures,
                batch_id=batch.id,
                force=body.force,
                source_name=filename,
                raw_bytes=data,
                raw_media_type=media,
                extraction=extraction,
            )
        except (ValueError, OSError) as exc:
            await record_failure(
                session,
                batch=batch,
                filename=filename,
                reason=str(exc) or "parse_failed",
                user_id=principal.user_id,
                raw_bytes=data,
                raw_media_type=media,
            )
            continue
        sidecar_error = sidecar_errors.get(filename)
        if sidecar_error is not None:
            # The sidecar row was dropped; the file's stored role/metadata falls back to
            # batch defaults. Surface that on the file and keep direct indexing from
            # approving metadata an editor never confirmed (warning not in allowlist).
            warnings.append(DocumentWarning(code="metadata_sidecar_invalid", message=sidecar_error))
            document.warnings = [item.model_dump(mode="json") for item in warnings]
        await _maybe_approve_directly(
            session,
            document=document,
            warning_codes=[warning.code for warning in warnings],
            duplicate_of=duplicate_of,
            license_confirmed=body.license_confirmed,
            force=body.force,
            submitter=submitter,
            instance=instance,
            four_eyes_enabled=four_eyes.enabled,
            batch=True,
        )
    for url in body.urls:
        try:
            page = await fetch_readable(
                url,
                settings,
                user_id=principal.user_id,
                request_id=batch.id,
                api_key_id=principal.api_key_id,
            )
        except (UrlSafetyError, UrlFetchError) as exc:
            await record_failure(
                session,
                batch=batch,
                filename=url,
                reason=str(exc),
                user_id=principal.user_id,
            )
            continue
        metadata = body.metadata.model_copy(deep=True)
        if metadata.title is None:
            metadata.title = page.title or url
        content, content_type, extraction = await url_document_content_with_meta(
            page, settings=settings
        )
        decision = request.app.state.language.resolve(content[:4000], None)
        try:
            document, _version, warnings, duplicate_of, _document_estimate = await create_document(
                session,
                settings=settings,
                publishers=request.app.state.publishers,
                instance=instance,
                user_id=principal.user_id,
                content=content,
                content_type=content_type,
                size_bytes=page.size_bytes,
                metadata=metadata,
                detected_language=decision.detected,
                unsupported_language=decision.unsupported,
                source_url=page.url,
                batch_id=batch.id,
                force=body.force,
                raw_bytes=page.raw_bytes,
                raw_media_type=page.content_type,
                extraction=extraction,
            )
        except (ValueError, OSError) as exc:
            await record_failure(
                session,
                batch=batch,
                filename=url,
                reason=str(exc) or "parse_failed",
                user_id=principal.user_id,
            )
            continue
        await _maybe_approve_directly(
            session,
            document=document,
            warning_codes=[warning.code for warning in warnings],
            duplicate_of=duplicate_of,
            license_confirmed=body.license_confirmed,
            force=body.force,
            submitter=submitter,
            instance=instance,
            four_eyes_enabled=four_eyes.enabled,
            batch=True,
        )
    await finalise_batch(session, batch)
    await session.commit()
    info = await batch_to_api(session, batch, warnings=zip_warnings)
    return BatchResponse(batch=info)


@router.post("/documents/batches/estimate", response_model=BatchEstimateResponse)
async def estimate_batch(
    request: Request,
    principal: Submit,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BatchEstimateResponse:
    """Estimate a batch without creating documents, so the UI can show the cost first.

    The same upload rules apply: ZIP entries are sanitised and the total size and count
    limits are enforced. No parsing, no model call and no document row.
    """
    content_type = request.headers.get("content-type", "")
    if not content_type.startswith("multipart/form-data"):
        raise AppError(422, "invalid_input", "A batch estimate must be multipart.")
    form = await request.form()
    payload_part = form.get("payload")
    payload_raw = payload_part if isinstance(payload_part, str) else "{}"
    try:
        body = BatchSubmitRequest.model_validate_json(payload_raw)
    except ValueError as exc:
        raise AppError(422, "validation_error", "The batch payload is invalid.") from exc
    uploads: list[tuple[str, bytes, str]] = []
    for key, value in form.multi_items():
        if key in {"files", "file"} and isinstance(value, UploadFile):
            data = await value.read()
            await value.close()
            uploads.append(
                (value.filename or "upload", data, value.content_type or "application/octet-stream")
            )
    warnings: list[str] = []
    archive = form.get("archive")
    if isinstance(archive, UploadFile):
        zip_data = await archive.read()
        await archive.close()
        zipped, warnings = sanitise_zip(zip_data, request.app.state.settings)
        uploads.extend(zipped)
    if len(uploads) + len(body.urls) > 100:
        raise AppError(413, "payload_too_large", "A batch accepts at most 100 files.")
    total = sum(len(data) for _, data, _ in uploads)
    if total > 200_000_000:
        raise AppError(413, "payload_too_large", "The batch exceeds the total size limit.")
    estimate = estimate_batch_uploads(uploads, request.app.state.settings)
    remaining = await budget_remaining(session, request.app.state.settings)
    return BatchEstimateResponse(
        estimate_usd=estimate,
        budget_remaining_usd=round(remaining, 6),
        exceeds_budget=estimate > remaining,
        files=[
            BatchEstimateFile(filename=filename, size_bytes=len(data))
            for filename, data, _media in uploads
        ],
        warnings=[DocumentWarning(code="zip_sanitized", message=item) for item in warnings],
    )


@router.get("/documents/batches/{batch_id}", response_model=BatchResponse)
async def get_batch(
    batch_id: str,
    principal: Annotated[Principal, Depends(require_permission("documents:submit"))],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BatchResponse:
    batch = await session.get(DocumentBatch, batch_id)
    if batch is None:
        raise AppError(404, "not_found", "The batch does not exist.")
    if batch.submitted_by != principal.user_id and not principal.has("documents:review"):
        raise AppError(404, "not_found", "The batch does not exist.")
    return BatchResponse(batch=await batch_to_api(session, batch))


@router.post("/documents/batches/{batch_id}/approve")
async def approve_batch(
    batch_id: str,
    body: BatchActionRequest,
    request: Request,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    batch = await session.get(DocumentBatch, batch_id)
    if batch is None:
        raise AppError(404, "not_found", "The batch does not exist.")
    if not body.license_confirmed:
        raise AppError(422, "license_not_confirmed", "The license must be confirmed.")
    if not body.document_ids:
        raise AppError(422, "invalid_input", "At least one document id is required.")
    four_eyes = await effective_four_eyes(session, request.app.state.settings)
    results: list[dict[str, Any]] = []
    for document_id in body.document_ids:
        document = await session.get(Document, document_id)
        if document is None or document.batch_id != batch.id:
            results.append({"document_id": document_id, "error": "not_found"})
            continue
        if document.state not in {"ready", "warning", "parsed"}:
            results.append({"document_id": document_id, "error": "invalid_state"})
            continue
        if four_eyes.enabled and document.submitted_by == principal.user_id:
            results.append({"document_id": document_id, "error": "four_eyes_required"})
            continue
        now = utcnow()
        previous_quality = apply_source_quality(
            document,
            body.source_quality,
            actor_id=principal.user_id,
            list_version=request.app.state.publishers.version,
        )
        document.state = "approved"
        document.approved_by = principal.user_id
        document.approved_at = now
        document.approval_method = "editor"
        await record_document_change(session, document=document)
        document.redistribution = body.redistribution
        document.notes = body.note
        document.updated_at = now
        session.add(
            JobRow(
                id=new_id("job"),
                kind="document_index",
                state="queued",
                payload={"document_id": document.id, "version": document.version},
                progress=0.0,
                user_id=principal.user_id,
                created_at=now,
            )
        )
        session.add(
            AuditLog(
                id=new_id("aud"),
                actor_id=principal.user_id,
                actor_type="user",
                action="document_approved",
                object_type="document",
                object_id=document.id,
                detail={
                    "redistribution": body.redistribution,
                    "source_quality": body.source_quality,
                    "previous_source_quality": previous_quality,
                    "note": body.note,
                    "batch": True,
                },
                created_at=now,
            )
        )
        results.append({"document_id": document_id, "state": "approved"})
    await batch_to_api(session, batch)
    batch.state = "approved"
    batch.updated_at = utcnow()
    await session.commit()
    return {"results": results}


@router.post("/documents/batches/{batch_id}/reject")
async def reject_batch(
    batch_id: str,
    body: BatchRejectRequest,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    batch = await session.get(DocumentBatch, batch_id)
    if batch is None:
        raise AppError(404, "not_found", "The batch does not exist.")
    results: list[dict[str, Any]] = []
    for document_id in body.document_ids:
        document = await session.get(Document, document_id)
        if document is None or document.batch_id != batch.id:
            results.append({"document_id": document_id, "error": "not_found"})
            continue
        now = utcnow()
        previous_state = document.state
        document.state = "rejected"
        document.notes = body.reason
        document.updated_at = now
        if previous_state in {"approved", "indexing", "indexed"}:
            await record_document_change(session, document=document, deleted=True)
        # A bulk rejection can hit a document whose approval index job is still queued.
        cancelled_jobs = await cancel_queued_index_jobs(
            session, document.id, reason="document_rejected"
        )
        detail: dict[str, Any] = {"reason": body.reason, "batch": True}
        if cancelled_jobs:
            detail["cancelled_index_jobs"] = cancelled_jobs
        session.add(
            AuditLog(
                id=new_id("aud"),
                actor_id=principal.user_id,
                actor_type="user",
                action="document_rejected",
                object_type="document",
                object_id=document.id,
                detail=detail,
                created_at=now,
            )
        )
        results.append({"document_id": document_id, "state": "rejected"})
    batch.state = "rejected"
    batch.updated_at = utcnow()
    await session.commit()
    return {"results": results}


@router.post("/documents/batches/{batch_id}/retry")
async def retry_batch(
    batch_id: str,
    body: BatchRetryRequest,
    request: Request,
    principal: Review,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    batch = await session.get(DocumentBatch, batch_id)
    if batch is None:
        raise AppError(404, "not_found", "The batch does not exist.")
    if not body.document_ids:
        raise AppError(422, "invalid_input", "At least one document id is required.")
    results: list[dict[str, Any]] = []
    for document_id in body.document_ids:
        document = await session.get(Document, document_id)
        if document is None or document.batch_id != batch.id:
            results.append({"document_id": document_id, "error": "not_found"})
            continue
        if document.state != "failed":
            results.append({"document_id": document_id, "error": "invalid_state"})
            continue
        version = await _latest_version(session, document)
        if version is None:
            results.append({"document_id": document_id, "error": "not_found"})
            continue
        error = await retry_failed_document(
            session,
            document=document,
            version=version,
            settings=request.app.state.settings,
        )
        if error is not None:
            results.append(
                {"document_id": document_id, "error": error.code, "message": error.message}
            )
        else:
            previous_state = "failed"
            now = utcnow()
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    actor_id=principal.user_id,
                    actor_type="user",
                    action="document_retried",
                    object_type="document",
                    object_id=document.id,
                    detail={
                        "previous_state": previous_state,
                        "state": document.state,
                        "batch": True,
                    },
                    created_at=now,
                )
            )
            results.append({"document_id": document_id, "state": document.state})
    await finalise_batch(session, batch)
    await session.commit()
    return {"results": results}
