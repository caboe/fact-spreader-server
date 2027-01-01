"""Worker queue ordering and index-job approval guard (IMPLEMENT Phase 1/4).

A URL batch creates one `document_index` job per file. A user's check must not wait
behind all of them; the worker claims interactive checks first.

The second half is the H6 regression: a document can be rejected, withdrawn, deleted or
replaced by a newer peer version after its index job was queued. A long-priority index job
must then not insert the document into LightRAG, and the state change must cancel the
queued job so it never becomes evidence (hard invariant 5).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
import pytest
from app.core.config import Settings
from app.core.ids import new_id, sha256_text, utcnow
from app.db.models import Document, DocumentVersion
from app.db.models import Job as JobRow
from app.db.session import Database
from app.pipeline.runner import PipelineError
from app.services.documents import run_document_index_job
from app.worker import claim_job, run_once
from sqlalchemy import select

from tests.fakes import FakeLightRAG

pytestmark = pytest.mark.integration


async def test_a_check_is_claimed_before_an_older_document_index_job(
    app: Any, settings: Settings
) -> None:
    database = Database(settings)
    try:
        async with database.session_factory() as session:
            session.add_all(
                [
                    JobRow(
                        id=new_id("job"),
                        kind="document_index",
                        state="queued",
                        payload={},
                        progress=0.0,
                        attempts=0,
                        created_at=utcnow() - timedelta(minutes=5),
                    ),
                    JobRow(
                        id=new_id("job"),
                        kind="check",
                        state="queued",
                        payload={},
                        progress=0.0,
                        attempts=0,
                        created_at=utcnow(),
                    ),
                ]
            )
            await session.commit()
            first = await claim_job(session, "worker:test")
            assert first is not None
            assert first.kind == "check"
            second = await claim_job(session, "worker:test")
            assert second is not None
            assert second.kind == "document_index"
    finally:
        await database.dispose()


async def _submit_text_document(client: httpx.AsyncClient) -> str:
    response = await client.post(
        "/v1/documents",
        json={
            "input": {"type": "text", "text": "# Housing\n\nRents rose by 4 percent in 2025."},
            "metadata": {
                "title": "Housing report",
                "publisher": "Federal Statistical Office",
                "license": "CC0-1.0",
                "redistribution": "full_text",
                "language": "en",
            },
        },
    )
    assert response.status_code == 202, response.text
    return str(response.json()["document"]["id"])


async def _approve(client: httpx.AsyncClient, document_id: str) -> None:
    response = await client.post(
        f"/v1/documents/{document_id}/approve",
        json={
            "license_confirmed": True,
            "redistribution": "full_text",
            "source_quality": "B",
        },
    )
    assert response.status_code == 200, response.text


async def _queued_index_job_id(app: Any, document_id: str) -> str:
    async with app.state.db.session_factory() as session:
        job = (
            (await session.execute(_index_jobs_for(document_id).order_by(JobRow.created_at.desc())))
            .scalars()
            .first()
        )
        assert job is not None
        assert job.state == "queued"
        return str(job.id)


def _index_jobs_for(document_id: str) -> Any:
    return select(JobRow).where(
        JobRow.kind == "document_index",
        JobRow.payload["document_id"].astext == document_id,
    )


async def _queue_again(app: Any, job_id: str) -> None:
    """Put a cancelled/failed job back in the queue as if the claim won a race."""
    async with app.state.db.session_factory() as session:
        job = await session.get(JobRow, job_id)
        assert job is not None
        job.state = "queued"
        job.error = None
        job.finished_at = None
        await session.commit()


async def _run_job(
    app: Any, job_id: str, *, document_id: str
) -> tuple[PipelineError | None, FakeLightRAG]:
    """Run one index job with a fake LightRAG; return the abort and the fake."""
    fake = FakeLightRAG(document_id=document_id, passage="unused")
    error: PipelineError | None = None
    async with app.state.db.session_factory() as session:
        job = await session.get(JobRow, job_id)
        assert job is not None
        try:
            await run_document_index_job(
                session,
                settings=app.state.settings,
                lightrag=fake,  # type: ignore[arg-type]
                job=job,
            )
        except PipelineError as exc:
            error = exc
        finally:
            await session.rollback()
    return error, fake


class _WithdrawDuringWaitFakeLightRAG(FakeLightRAG):
    """A tombstone commits while the index job waits for its LightRAG track."""

    def __init__(self, *, app: Any, document_id: str) -> None:
        super().__init__(document_id=document_id, passage="unused")
        self._app = app

    async def wait_until_track_processed(
        self,
        track_id: str,
        *,
        file_source: str | None = None,
        timeout_seconds: float = 900.0,
    ) -> None:
        await super().wait_until_track_processed(
            track_id, file_source=file_source, timeout_seconds=timeout_seconds
        )
        async with self._app.state.db.session_factory() as session:
            document = await session.get(Document, self.document_id)
            assert document is not None
            document.state = "withdrawn"
            await session.commit()


async def test_a_tombstone_during_the_lightrag_wait_removes_the_inserted_source(
    app: Any, client: httpx.AsyncClient
) -> None:
    """Regression for H6: a withdrawal racing the insert must win and clean up."""
    document_id = await _submit_text_document(client)
    await _approve(client, document_id)
    job_id = await _queued_index_job_id(app, document_id)
    fake = _WithdrawDuringWaitFakeLightRAG(app=app, document_id=document_id)

    async with app.state.db.session_factory() as session:
        job = await session.get(JobRow, job_id)
        assert job is not None
        with pytest.raises(PipelineError) as aborted:
            await run_document_index_job(
                session,
                settings=app.state.settings,
                lightrag=fake,  # type: ignore[arg-type]
                job=job,
            )
        assert aborted.value.code == "document_state_changed"
        await session.rollback()

    # The job removed what it had just inserted instead of leaving it as evidence.
    assert len(fake.inserted) == 1
    assert fake.deleted == ["doc-lightrag-0"]
    state = await client.get(f"/v1/documents/{document_id}")
    assert state.json()["state"] == "withdrawn"


async def test_a_rejected_document_is_not_indexed_by_its_queued_job(
    app: Any, client: httpx.AsyncClient
) -> None:
    """Regression for H6: rejecting after approval must not index the document."""
    document_id = await _submit_text_document(client)
    await _approve(client, document_id)
    job_id = await _queued_index_job_id(app, document_id)

    rejected = await client.post(
        f"/v1/documents/{document_id}/reject", json={"reason": "The figures were wrong."}
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["state"] == "rejected"
    async with app.state.db.session_factory() as session:
        job = await session.get(JobRow, job_id)
        assert job is not None
        assert job.state == "cancelled"
        assert job.error is not None
        assert job.error["code"] == "index_job_cancelled"

    # Defence in depth: if the claim won the race against the cancellation, the run-time
    # guard still refuses the insert and never sets `indexed`.
    await _queue_again(app, job_id)
    error, fake = await _run_job(app, job_id, document_id=document_id)
    assert error is not None
    assert error.code == "document_not_approved"
    assert fake.inserted == []
    state = await client.get(f"/v1/documents/{document_id}")
    assert state.status_code == 200
    assert state.json()["state"] == "rejected"


async def test_a_withdrawn_document_is_not_indexed_by_its_queued_job(
    app: Any, client: httpx.AsyncClient
) -> None:
    """Regression for H6: a withdrawal must cancel the queued index job first."""
    document_id = await _submit_text_document(client)
    await _approve(client, document_id)
    job_id = await _queued_index_job_id(app, document_id)
    app.state.lightrag = FakeLightRAG(document_id=document_id, passage="unused")

    withdrawn = await client.post(
        f"/v1/documents/{document_id}/withdraw", json={"reason": "Retracted by the publisher."}
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["state"] == "withdrawn"
    async with app.state.db.session_factory() as session:
        job = await session.get(JobRow, job_id)
        assert job is not None
        assert job.state == "cancelled"
        assert job.error is not None
        assert job.error["code"] == "index_job_cancelled"

    await _queue_again(app, job_id)
    error, fake = await _run_job(app, job_id, document_id=document_id)
    assert error is not None
    assert error.code == "document_not_approved"
    assert fake.inserted == []
    state = await client.get(f"/v1/documents/{document_id}")
    assert state.json()["state"] == "withdrawn"


async def test_a_deleted_document_is_not_indexed_by_a_queued_job(
    app: Any, client: httpx.AsyncClient
) -> None:
    """Regression for H6: soft deletion must not leave a job that indexes the row."""
    document_id = await _submit_text_document(client)
    now = utcnow()
    job_id = new_id("job")
    async with app.state.db.session_factory() as session:
        session.add(
            JobRow(
                id=job_id,
                kind="document_index",
                state="queued",
                payload={"document_id": document_id, "version": 1},
                progress=0.0,
                attempts=0,
                created_at=now,
            )
        )
        await session.commit()

    deleted = await client.delete(f"/v1/documents/{document_id}")
    assert deleted.status_code == 204
    async with app.state.db.session_factory() as session:
        job = await session.get(JobRow, job_id)
        assert job is not None
        assert job.state == "cancelled"

    await _queue_again(app, job_id)
    error, fake = await _run_job(app, job_id, document_id=document_id)
    assert error is not None
    assert error.code == "document_deleted"
    assert fake.inserted == []
    assert (await client.get(f"/v1/documents/{document_id}")).status_code == 404


async def test_a_job_for_an_old_version_does_not_index_a_newer_one(
    app: Any, client: httpx.AsyncClient
) -> None:
    """Regression for H6: a peer upgrade must not make the unapproved v2 evidence."""
    document_id = await _submit_text_document(client)
    await _approve(client, document_id)
    job_id = await _queued_index_job_id(app, document_id)

    # Simulate the federation import upgrade: local version 2 arrives and is not approved.
    new_content = "An unapproved second version from the peer."
    new_hash = sha256_text(new_content)
    async with app.state.db.session_factory() as session:
        document = await session.get(Document, document_id)
        assert document is not None
        document.version = 2
        document.state = "ready"
        document.approved_at = None
        document.approved_by = None
        document.content_hash = new_hash
        session.add(
            DocumentVersion(
                id=new_id("ver"),
                document_id=document_id,
                version=2,
                content_hash=new_hash,
                content_md=new_content,
                size_bytes=len(new_content),
                created_at=utcnow(),
            )
        )
        await session.commit()

    # A real worker run records the clear failure reason instead of indexing.
    database = Database(app.state.settings)
    try:
        assert await run_once(database, app.state.settings, "worker:test") is True
    finally:
        await database.dispose()
    async with app.state.db.session_factory() as session:
        job = await session.get(JobRow, job_id)
        assert job is not None
        assert job.state == "failed"
        assert job.error is not None
        assert job.error["code"] == "stale_index_job"

    # And the insert itself never happens.
    await _queue_again(app, job_id)
    error, fake = await _run_job(app, job_id, document_id=document_id)
    assert error is not None
    assert error.code == "stale_index_job"
    assert fake.inserted == []
    state = await client.get(f"/v1/documents/{document_id}")
    assert state.json()["state"] == "ready"


class _PurgeDuringWaitFakeLightRAG(FakeLightRAG):
    """A withdraw and purge commit during the track wait; the insert lands afterwards."""

    def __init__(self, *, app: Any, client: httpx.AsyncClient, document_id: str) -> None:
        super().__init__(document_id=document_id, passage="unused")
        self._app = app
        self._client = client
        self.visible = False

    async def document_status(self) -> dict[str, Any]:
        if not self.visible:
            # The async insert has not written its document record yet, so the
            # withdrawal's LightRAG delete finds nothing to remove.
            return {"statuses": {"processed": []}}
        return await super().document_status()

    async def wait_until_track_processed(
        self,
        track_id: str,
        *,
        file_source: str | None = None,
        timeout_seconds: float = 900.0,
    ) -> None:
        await super().wait_until_track_processed(
            track_id, file_source=file_source, timeout_seconds=timeout_seconds
        )
        withdrawn = await self._client.post(
            f"/v1/documents/{self.document_id}/withdraw",
            json={"reason": "withdraw while index job runs"},
        )
        assert withdrawn.status_code == 200, withdrawn.text
        purged = await self._client.post(
            f"/v1/documents/{self.document_id}/purge",
            json={"reason": "purge before track processed"},
        )
        assert purged.status_code == 204, purged.text
        self.visible = True


async def test_a_purge_during_the_lightrag_wait_removes_the_inserted_source_and_aborts(
    app: Any, client: httpx.AsyncClient
) -> None:
    """Regression: purging a withdrawn document during indexing stranded LightRAG chunks.

    The post-wait re-check used ``scalar_one()``, which crashed with ``NoResultFound``
    before the H6 cleanup block, leaving the purged document retrievable (invariant 5).
    """
    document_id = await _submit_text_document(client)
    await _approve(client, document_id)
    job_id = await _queued_index_job_id(app, document_id)
    fake = _PurgeDuringWaitFakeLightRAG(app=app, client=client, document_id=document_id)
    app.state.lightrag = fake

    async with app.state.db.session_factory() as session:
        job = await session.get(JobRow, job_id)
        assert job is not None
        with pytest.raises(PipelineError) as aborted:
            await run_document_index_job(
                session,
                settings=app.state.settings,
                lightrag=fake,  # type: ignore[arg-type]
                job=job,
            )
        assert aborted.value.code == "document_purged"
        assert aborted.value.retryable is False
        await session.rollback()

    assert len(fake.inserted) == 1
    assert fake.deleted == ["doc-lightrag-0"]
    async with app.state.db.session_factory() as session:
        assert await session.get(Document, document_id) is None
