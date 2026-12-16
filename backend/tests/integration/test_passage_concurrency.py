"""Concurrent checks must share a passage row without a unique violation.

Baseline-B run 1 lost claim-003 to an IntegrityError on uq_passage_version_hash: two
concurrent checks retrieved the same chunk and both inserted its passage row. Passage
persistence is now an idempotent upsert in a short transaction, so either caller returns
the same row and only one row exists.
"""

from __future__ import annotations

import asyncio

import pytest
from app.core.ids import new_id, sha256_text, utcnow
from app.db.models import Document, DocumentVersion, Instance, Passage
from app.db.session import Database
from app.pipeline.runner import _ensure_passage
from sqlalchemy import func, select

pytestmark = pytest.mark.integration


async def test_concurrent_checks_share_one_passage_row(app: object, settings: object) -> None:
    database = Database(settings)  # type: ignore[arg-type]
    try:
        async with database.session_factory() as session:
            instance = (await session.execute(select(Instance).limit(1))).scalar_one()
            now = utcnow()
            content = "Concurrent retrieval returns this same chunk."
            content_hash = sha256_text(content)
            document_id = new_id("doc")
            version_id = new_id("ver")
            session.add(
                Document(
                    id=document_id,
                    title="Concurrency fixture",
                    publisher="Test publisher",
                    authors=[],
                    source_quality="A",
                    source_quality_basis={},
                    domain_tags=[],
                    language="en",
                    redistribution="full_text",
                    origin_instance_id=instance.id,
                    origin_document_id=document_id,
                    content_hash=content_hash,
                    state="indexed",
                    version=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            await session.flush()
            session.add(
                DocumentVersion(
                    id=version_id,
                    document_id=document_id,
                    version=1,
                    content_hash=content_hash,
                    content_md=content,
                    size_bytes=len(content),
                    created_at=now,
                )
            )
            await session.commit()

        passage_hash = sha256_text(content)

        async def upsert() -> Passage:
            async with database.session_factory() as session:
                return await _ensure_passage(
                    session,
                    document_version_id=version_id,
                    passage_hash=passage_hash,
                    text=content,
                    locator="chunk 0",
                )

        first, second = await asyncio.gather(upsert(), upsert())
        assert first.id == second.id
        async with database.session_factory() as session:
            count = (
                await session.execute(
                    select(func.count(Passage.id)).where(
                        Passage.document_version_id == version_id,
                        Passage.content_hash == passage_hash,
                    )
                )
            ).scalar_one()
        assert count == 1
    finally:
        await database.dispose()
