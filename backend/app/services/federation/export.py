"""Build a document bundle for a peer (PROTOCOL §17.4).

Only a current, locally owned document is served. The bundle carries no approving person,
no submitter, no internal editorial notes and no figure URLs; descriptions travel inside
the Markdown. A document whose ``via_instance_id`` is set was received from a peer and is
never passed on. The source-quality basis is copied without the editorial entry, which
contains an acting user id for an override (finding FED-14).
"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import (
    DocumentWarning,
    FederationBundle,
    FederationBundleApproval,
    FederationDocument,
    FederationDocumentApproval,
    FederationProvenance,
    FederationSummary,
)
from app.core.config import Settings
from app.core.errors import AppError
from app.db.models import Document, DocumentVersion, Instance
from app.llm.client import TextLLM
from app.services.documents import document_to_api
from app.services.federation.content import build_content
from app.services.federation.summary import generate_summary


async def build_bundle(
    document: Document,
    version: DocumentVersion | None,
    *,
    instance: Instance,
    settings: Settings,
    session: AsyncSession,
    summary_llm: TextLLM | None = None,
) -> FederationBundle:
    if document.deleted or document.state == "withdrawn":
        raise AppError(410, "document_withdrawn", "The document has been withdrawn.")
    if (
        document.via_instance_id is not None
        or document.origin_instance_id != instance.id
        or document.origin_document_id != document.id
    ):
        raise AppError(
            403, "not_owned", "This instance does not own the document and cannot export it."
        )
    if document.state not in {"approved", "indexing", "indexed"} or document.approved_at is None:
        raise AppError(409, "not_exportable", "The document is not approved for export.")

    content, content_warnings = build_content(document, version, settings=settings)
    info = document_to_api(document, version=version, show_identity=False)
    exported = FederationDocument(
        **info.model_dump(exclude={"approval", "figures", "source_quality_basis"}),
        source_quality_basis=_export_source_quality_basis(document.source_quality_basis),
        # The internal editorial note is not part of the approval a peer receives; only
        # the fact, time and method of approval travel (finding FED-14).
        approval=FederationDocumentApproval(
            approved_at=document.approved_at,
            method=_method(document),
            peer_instance_id=document.via_instance_id,
        ),
        figures=[],
    )
    warnings: list[DocumentWarning] = [
        DocumentWarning.model_validate(item)
        for item in (document.warnings or [])
        if isinstance(item, dict)
    ]
    warnings.extend(content_warnings)
    summary: FederationSummary | None = None
    if content.mode != "metadata_only" and version is not None:
        summary, summary_warning = await generate_summary(
            session,
            document=document,
            version=version,
            settings=settings,
            llm=summary_llm,
        )
        if summary_warning is not None:
            warnings.append(summary_warning)
    return FederationBundle(
        document=exported,
        content=content,
        summary=summary,
        approval=FederationBundleApproval(
            instance_id=instance.id,
            approved_at=document.approved_at,
            method=_method(document),
            license_confirmed=document.license is not None,
            redistribution=document.redistribution,
        ),
        provenance_chain=[
            FederationProvenance(instance_id=instance.id, approved_at=document.approved_at)
        ],
        warnings=warnings,
    )


def _method(document: Document) -> Literal["editor", "peer_adoption"]:
    # The federation protocol has only these two values. A local direct approval travels
    # as "editor" until a later protocol version adds "direct" (D155, PROTOCOL §17.5);
    # the local document and its audit keep the direct method.
    if document.approval_method == "peer_adoption":
        return "peer_adoption"
    return "editor"


def _export_source_quality_basis(basis: dict[str, Any] | None) -> dict[str, Any]:
    """Copy a grade basis without fields that identify a local editor.

    ``apply_source_quality`` records ``entry: "editorial:usr_…"`` for a document-level
    override. The approving person's identity must never leave the instance, so the
    editorial entry is dropped; the rest of the basis (source, list version, declared
    grade) is provenance a peer may see (finding FED-14).
    """
    return {str(key): value for key, value in (basis or {}).items() if str(key) != "entry"}
