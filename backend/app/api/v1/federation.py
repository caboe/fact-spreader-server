"""The served federation surface (PROTOCOL §17.4).

Every endpoint requires a valid Ed25519 signature from a registered peer whose ``serve``
flag is on. There is no unauthenticated read and no inbound write in v2.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import (
    FederationBundle,
    FederationChange,
    FederationChangesPage,
    FederationManifest,
    FederationManifestPolicy,
)
from app.contracts.enums import DocumentRole
from app.core.config import Settings
from app.core.errors import AppError
from app.db.models import Document, DocumentChange, Instance
from app.db.session import get_session
from app.services.documents import latest_version
from app.services.federation import FEDERATION_PROTOCOL_VERSION
from app.services.federation.auth import PeerPrincipal, require_serve, require_signed_peer
from app.services.federation.changes import exportable_statement
from app.services.federation.content import export_policy
from app.services.federation.cursor import decode_cursor, encode_cursor
from app.services.federation.export import build_bundle

router = APIRouter(prefix="/v1/federation", tags=["federation"])
SignedPeer = Annotated[PeerPrincipal, Depends(require_signed_peer)]


async def _instance(session: AsyncSession) -> Instance:
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        raise AppError(503, "setup_required", "The instance has not been initialised yet.")
    return instance


@router.get("/manifest", response_model=FederationManifest)
async def manifest(
    request: Request,
    principal: SignedPeer,
    session: Annotated[AsyncSession, Depends(get_session)],
    include_interpretations: bool = Query(default=False),
) -> FederationManifest:
    require_serve(principal)
    settings: Settings = request.app.state.settings
    instance = await _instance(session)
    conditions = [*exportable_statement(), Document.origin_document_id == Document.id]
    if not include_interpretations:
        conditions.append(Document.document_role == DocumentRole.EVIDENCE.value)
    count = (await session.execute(select(func.count(Document.id)).where(*conditions))).scalar_one()
    return FederationManifest(
        instance_id=instance.id,
        protocol_version=FEDERATION_PROTOCOL_VERSION,
        corpus_version=instance.corpus_version,
        document_count=int(count),
        policy=FederationManifestPolicy(**export_policy(settings)),
    )


@router.get("/changes", response_model=FederationChangesPage)
async def changes(
    request: Request,
    principal: SignedPeer,
    session: Annotated[AsyncSession, Depends(get_session)],
    cursor: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    include_interpretations: bool = Query(default=False),
) -> FederationChangesPage:
    require_serve(principal)
    settings: Settings = request.app.state.settings
    instance = await _instance(session)
    position = 0
    if cursor:
        position = decode_cursor(settings, instance_id=instance.id, cursor=cursor)
    head = (await session.execute(select(func.max(DocumentChange.seq)))).scalar_one_or_none()
    if position > int(head or 0):
        raise AppError(400, "invalid_cursor", "The change cursor is beyond the current head.")
    changes_query = select(DocumentChange).where(DocumentChange.seq > position)
    if not include_interpretations:
        changes_query = changes_query.where(
            DocumentChange.document_role == DocumentRole.EVIDENCE.value
        )
    rows = list(
        (await session.execute(changes_query.order_by(DocumentChange.seq).limit(limit + 1)))
        .scalars()
        .all()
    )
    has_more = len(rows) > limit
    page = rows[:limit]
    next_cursor = (
        encode_cursor(settings, instance_id=instance.id, seq=int(page[-1].seq)) if page else None
    )
    return FederationChangesPage(
        data=[
            FederationChange(
                seq=int(row.seq),
                document_id=row.document_id,
                version=row.version,
                state=row.state,
                document_role=DocumentRole(row.document_role),
                license=row.license,
                redistribution=row.redistribution,
                content_hash=row.content_hash,
                changed_at=row.changed_at,
                deleted=row.deleted,
            )
            for row in page
        ],
        next_cursor=next_cursor,
        has_more=has_more,
    )


@router.get("/documents/{document_id}", response_model=FederationBundle)
async def document_bundle(
    document_id: str,
    request: Request,
    principal: SignedPeer,
    session: Annotated[AsyncSession, Depends(get_session)],
    include_interpretations: bool = Query(default=False),
) -> FederationBundle:
    require_serve(principal)
    document = await session.get(Document, document_id)
    if document is None:
        raise AppError(404, "not_found", "The document does not exist.")
    if document.deleted or document.state == "withdrawn":
        raise AppError(410, "document_withdrawn", "The document has been withdrawn.")
    if not include_interpretations and document.document_role != DocumentRole.EVIDENCE.value:
        raise AppError(404, "not_found", "The document does not exist.")
    version = await latest_version(session, document)
    instance = await _instance(session)
    return await build_bundle(
        document,
        version,
        instance=instance,
        settings=request.app.state.settings,
        session=session,
        summary_llm=getattr(request.app.state, "federation_summary_llm", None),
    )
