"""The append-only export change log (PROTOCOL §17.4).

Every state change that affects export writes one row in the same transaction as the
document update. A transaction-scoped advisory lock serialises the inserts, which makes
``seq`` order equal commit order: a writer cannot obtain a lower sequence and commit after
a reader has already advanced past it. Rows are never updated or pruned.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import utcnow
from app.db.models import Document, DocumentChange, Instance

# Arbitrary but stable key; the instance identity uses its own (see ``identity.py``).
CHANGE_FEED_LOCK_KEY = 0x66656401


async def record_document_change(
    session: AsyncSession,
    *,
    document: Document,
    deleted: bool = False,
    changed_at: datetime | None = None,
    document_role: str | None = None,
) -> DocumentChange | None:
    """Append one export change for a locally owned document.

    Imported documents and documents that are not owned by this instance are skipped: an
    instance never passes on what it received. The caller runs this inside the transaction
    that changes the document, before the commit.
    """
    instance_id = (await session.execute(select(Instance.id).limit(1))).scalar_one_or_none()
    if instance_id is None:
        return None
    if document.via_instance_id is not None:
        return None
    if document.origin_instance_id != instance_id or document.origin_document_id != document.id:
        return None
    await session.execute(select(func.pg_advisory_xact_lock(CHANGE_FEED_LOCK_KEY)))
    change = DocumentChange(
        document_id=document.id,
        version=document.version,
        state=document.state,
        document_role=document_role or getattr(document, "document_role", None) or "evidence",
        license=document.license,
        redistribution=document.redistribution,
        content_hash=document.content_hash,
        deleted=deleted,
        changed_at=changed_at or utcnow(),
    )
    session.add(change)
    await session.flush()
    return change


def exportable_statement() -> tuple[Any, ...]:
    """The document filter shared by the manifest, the bundle and the count."""
    return (
        Document.deleted.is_(False),
        Document.via_instance_id.is_(None),
        Document.state.in_(("approved", "indexing", "indexed")),
    )
