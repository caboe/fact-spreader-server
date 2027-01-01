"""The change log's commit ordering and the v2 migration backfill (PROTOCOL §17.4)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.core.ids import new_id, sha256_text, utcnow
from app.db.models import Document, Instance
from app.services.federation.changes import record_document_change
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

pytestmark = [pytest.mark.integration, pytest.mark.federation]

BACKEND = Path(__file__).resolve().parents[2]
PREVIOUS_HEAD = "b8e2f4a6c1d3"


async def _seed_document(session: AsyncSession, instance: Instance, title: str) -> str:
    document_id = new_id("doc")
    session.add(
        Document(
            id=document_id,
            title=title,
            publisher="Test",
            authors=[],
            source_quality="A",
            source_quality_basis={},
            domain_tags=[],
            language="en",
            redistribution="metadata_only",
            origin_instance_id=instance.id,
            origin_document_id=document_id,
            origin_version=1,
            content_hash=sha256_text(title),
            state="approved",
            version=1,
            warnings=[],
            figures=[],
            deleted=False,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
    )
    await session.commit()
    return document_id


async def _record_and_commit(factory: async_sessionmaker[AsyncSession], document_id: str) -> int:
    async with factory() as session:
        document = await session.get(Document, document_id)
        assert document is not None
        document.state = "withdrawn"
        change = await record_document_change(session, document=document, deleted=True)
        assert change is not None
        seq = int(change.seq)
        await session.commit()
        return seq


async def test_a_change_committed_after_a_cursor_read_cannot_be_skipped(app: object) -> None:
    """The advisory lock makes seq order equal commit order, so no cursor skips a commit."""
    factory = app.state.db.session_factory  # type: ignore[attr-defined]
    async with factory() as setup:
        instance = (await setup.execute(select(Instance).limit(1))).scalar_one()
        first_id = await _seed_document(setup, instance, "First")
        second_id = await _seed_document(setup, instance, "Second")

    first_session = factory()
    second_session_task: asyncio.Task[int] | None = None
    try:
        first = await first_session.get(Document, first_id)
        assert first is not None
        first.state = "withdrawn"
        change = await record_document_change(first_session, document=first, deleted=True)
        assert change is not None
        first_seq = int(change.seq)

        second_session_task = asyncio.create_task(_record_and_commit(factory, second_id))
        # The second transaction must wait for the first one to commit before it can
        # obtain a higher sequence; otherwise seq order would not be commit order.
        await asyncio.sleep(0.3)
        assert not second_session_task.done()
        await first_session.commit()
        second_seq = await asyncio.wait_for(second_session_task, timeout=5)
        assert second_seq > first_seq
    finally:
        await first_session.close()
        if second_session_task is not None and not second_session_task.done():
            second_session_task.cancel()
        await asyncio.gather(
            *([second_session_task] if second_session_task is not None else []),
            return_exceptions=True,
        )


def _alembic_upgrade(url: str, revision: str) -> None:
    previous = os.environ.get("ALEMBIC_DATABASE_URL")
    os.environ["ALEMBIC_DATABASE_URL"] = url
    try:
        config = Config(str(BACKEND / "alembic.ini"))
        command.upgrade(config, revision)
    finally:
        if previous is None:
            os.environ.pop("ALEMBIC_DATABASE_URL", None)
        else:
            os.environ["ALEMBIC_DATABASE_URL"] = previous


async def test_the_v2_migration_backfills_origin_version_and_seeds_exportable_documents(
    postgres: str,
) -> None:
    """A v1 corpus must appear as a snapshot without rewriting content (PROTOCOL §17.10)."""
    suffix = uuid4().hex[:8]
    name = f"migration_{suffix}"
    admin = create_async_engine(postgres, isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = postgres.rsplit("/", 1)[0] + "/" + name
    try:
        await asyncio.to_thread(_alembic_upgrade, url, PREVIOUS_HEAD)
        engine = create_async_engine(url)
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO documents
                        (id, title, publisher, authors, source_quality,
                         source_quality_basis, domain_tags, language, license,
                         redistribution, origin_instance_id, origin_document_id,
                         content_hash, state, version, deleted, created_at, updated_at)
                    VALUES
                        ('doc_local', 'Local', 'Test', '[]'::jsonb, 'A', '{}'::jsonb,
                         '[]'::jsonb, 'en', 'CC-BY-4.0', 'full_text', 'inst_old',
                         'doc_local', 'sha256:local', 'approved', 3, false, now(), now()),
                        ('doc_withdrawn', 'Withdrawn', 'Test', '[]'::jsonb, 'A',
                         '{}'::jsonb, '[]'::jsonb, 'en', NULL, 'metadata_only',
                         'inst_old', 'doc_withdrawn', 'sha256:gone', 'withdrawn',
                         1, false, now(), now()),
                        ('doc_imported', 'Imported', 'Test', '[]'::jsonb, 'B',
                         '{}'::jsonb, '[]'::jsonb, 'en', NULL, 'metadata_only',
                         'inst_peer', 'doc_peer_origin', 'sha256:imported', 'approved',
                         1, false, now(), now())
                    """
                )
            )
        await engine.dispose()

        await asyncio.to_thread(_alembic_upgrade, url, "head")

        engine = create_async_engine(url)
        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        "SELECT origin_version, via_instance_id FROM documents WHERE id='doc_local'"
                    )
                )
            ).one()
            assert row[0] == 3
            assert row[1] is None
            changes = (
                await connection.execute(
                    text(
                        "SELECT document_id, version, state, license, redistribution, deleted "
                        "FROM document_changes ORDER BY seq"
                    )
                )
            ).all()
            assert [change[0] for change in changes] == ["doc_local"]
            assert changes[0][1:] == (3, "approved", "CC-BY-4.0", "full_text", False)
            seeded_hash = (
                await connection.execute(
                    text("SELECT content_hash FROM document_changes ORDER BY seq")
                )
            ).scalar_one()
            assert seeded_hash == "sha256:local"
        await engine.dispose()
    finally:
        async with admin.connect() as connection:
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await admin.dispose()


def _alembic_downgrade(url: str, revision: str) -> None:
    previous = os.environ.get("ALEMBIC_DATABASE_URL")
    os.environ["ALEMBIC_DATABASE_URL"] = url
    try:
        config = Config(str(BACKEND / "alembic.ini"))
        command.downgrade(config, revision)
    finally:
        if previous is None:
            os.environ.pop("ALEMBIC_DATABASE_URL", None)
        else:
            os.environ["ALEMBIC_DATABASE_URL"] = previous


async def test_downgrade_after_a_purge_removes_orphan_change_rows_before_restoring_the_fk(
    postgres: str,
) -> None:
    """#5: upgrade head -> purge (FK-free tombstone survives) -> downgrade -> upgrade.

    Once a purged document left an orphaned row in ``document_changes``, recreating the
    foreign key unconditionally failed with a ForeignKeyViolation.
    """
    name = f"purge_down_{uuid4().hex[:8]}"
    admin = create_async_engine(postgres, isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = postgres.rsplit("/", 1)[0] + "/" + name
    try:
        await asyncio.to_thread(_alembic_upgrade, url, "head")
        engine = create_async_engine(url)
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO documents
                        (id, title, publisher, authors, source_quality,
                         source_quality_basis, domain_tags, language, license,
                         redistribution, origin_instance_id, origin_document_id,
                         content_hash, state, version, deleted, created_at, updated_at)
                    VALUES
                        ('doc_keep', 'Kept', 'Test', '[]'::jsonb, 'A', '{}'::jsonb,
                         '[]'::jsonb, 'en', 'CC-BY-4.0', 'full_text', 'inst_own',
                         'doc_keep', 'sha256:keep', 'withdrawn', 1, false, now(), now()),
                        ('doc_orphan', 'Purged', 'Test', '[]'::jsonb, 'A', '{}'::jsonb,
                         '[]'::jsonb, 'en', 'CC-BY-4.0', 'full_text', 'inst_own',
                         'doc_orphan', 'sha256:orphan', 'withdrawn', 1, false, now(), now())
                    """
                )
            )
            await connection.execute(
                text(
                    """
                    INSERT INTO document_changes
                        (document_id, version, state, document_role, license,
                         redistribution, content_hash, deleted, changed_at)
                    VALUES
                        ('doc_keep', 1, 'withdrawn', 'evidence', 'CC-BY-4.0',
                         'full_text', 'sha256:keep', true, now()),
                        ('doc_orphan', 1, 'withdrawn', 'evidence', 'CC-BY-4.0',
                         'full_text', 'sha256:orphan', true, now())
                    """
                )
            )
            # Simulate the purge: the FK is gone, so the tombstone row survives.
            await connection.execute(text("DELETE FROM documents WHERE id = 'doc_orphan'"))
            remaining = (
                await connection.execute(text("SELECT count(*) FROM document_changes"))
            ).scalar_one()
            assert remaining == 2
        await engine.dispose()

        await asyncio.to_thread(_alembic_downgrade, url, "9b1f4c2d7a80")

        engine = create_async_engine(url)
        async with engine.connect() as connection:
            doc_ids = [
                row[0]
                for row in (
                    await connection.execute(text("SELECT document_id FROM document_changes"))
                ).all()
            ]
            assert doc_ids == ["doc_keep"]
            fk_count = (
                await connection.execute(
                    text(
                        "SELECT count(*) FROM pg_constraint "
                        "WHERE conname = 'fk_document_changes_document_id_documents'"
                    )
                )
            ).scalar_one()
            assert fk_count == 1
        await engine.dispose()

        await asyncio.to_thread(_alembic_upgrade, url, "head")
    finally:
        async with admin.connect() as connection:
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await admin.dispose()
