"""Build a document bundle for a peer (PROTOCOL §17.4).

Only a current, locally owned document is served. The bundle carries no approving person,
no submitter and no figure URLs; descriptions travel inside the Markdown. A document whose
``via_instance_id`` is set was received from a peer and is never passed on.
"""

from __future__ import annotations

from typing import Literal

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
from app.services.documents import document_to_api
from app.services.federation.content import build_content


def build_bundle(
    document: Document,
    version: DocumentVersion | None,
    *,
    instance: Instance,
    settings: Settings,
) -> FederationBundle:
    if document.deleted or document.state == "withdrawn":
        raise AppError(410, "document_withdrawn", "The document has been withdrawn.")
    if document.via_instance_id is not None or document.origin_document_id != document.id:
        raise AppError(
            403, "not_owned", "This instance does not own the document and cannot export it."
        )
    if document.state not in {"approved", "indexing", "indexed"} or document.approved_at is None:
        raise AppError(409, "not_exportable", "The document is not approved for export.")

    content, content_warnings = build_content(document, version, settings=settings)
    info = document_to_api(document, version=version, show_identity=False)
    exported = FederationDocument(
        **info.model_dump(exclude={"approval", "figures"}),
        approval=FederationDocumentApproval(
            approved_at=document.approved_at,
            note=document.notes,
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
    # Phase 1 generates no summary: the content block carries the `summary_unavailable`
    # warning instead. A summary is never a quotation and never document text.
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
    return "peer_adoption" if document.approval_method == "peer_adoption" else "editor"
