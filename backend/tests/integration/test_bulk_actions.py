"""Frozen bulk selections and the actions that run over them (PROTOCOL §8.8)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
import pytest
from app.core.config import Settings
from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, Document, DocumentBulkAction, DocumentVersion, User
from app.db.models import Job as JobRow
from app.db.session import Database
from app.services.bulk_actions import SYNC_LIMIT, run_bulk_action_job
from app.worker import run_once
from sqlalchemy import func, select

pytestmark = pytest.mark.integration


async def _insert_documents(
    app: Any,
    count: int,
    *,
    title_prefix: str,
    state: str = "approved",
    source_quality: str = "D",
    redistribution: str = "full_text",
    via_instance_id: str | None = None,
) -> list[str]:
    now = utcnow()
    ids = [new_id("doc") for _ in range(count)]
    async with app.state.db.session_factory() as session:
        session.add_all(
            Document(
                id=document_id,
                title=f"{title_prefix} {index:03d}",
                publisher="Bulk Test Publisher",
                authors=[],
                source_quality=source_quality,
                source_quality_basis={"source": "shipped_list", "entry": "test"},
                domain_tags=[],
                language="en",
                license="CC0-1.0",
                redistribution=redistribution,
                origin_instance_id="inst_peer" if via_instance_id else "inst_test",
                origin_document_id=document_id,
                via_instance_id=via_instance_id,
                content_hash=f"sha256:{document_id}",
                state=state,
                version=1,
                approved_at=now if state in {"approved", "indexing", "indexed"} else None,
                deleted=False,
                created_at=now,
                updated_at=now,
            )
            for index, document_id in enumerate(ids)
        )
        session.add_all(
            DocumentVersion(
                id=new_id("ver"),
                document_id=document_id,
                version=1,
                content_hash=f"sha256:{document_id}",
                content_md="Bulk fixture content.",
                size_bytes=21,
                created_at=now,
            )
            for document_id in ids
        )
        await session.commit()
    return ids


async def _preview(
    client: httpx.AsyncClient, *, selector: dict[str, Any], action: dict[str, Any]
) -> httpx.Response:
    return await client.post(
        "/v1/documents/bulk/previews",
        json={"selector": selector, "action": action},
    )


async def _run_next_bulk_job(app: Any) -> None:
    async with app.state.db.session_factory() as session:
        job = (
            await session.execute(
                select(JobRow)
                .where(JobRow.kind == "document_bulk_action", JobRow.state == "queued")
                .order_by(JobRow.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
        job.state = "running"
        job.attempts = 1
        await session.commit()
        await run_bulk_action_job(session, job)
        job = await session.get(JobRow, job.id)
        assert job is not None
        job.state = "done"
        await session.commit()


@pytest.mark.asyncio
async def test_all_matches_reaches_documents_past_the_page_and_the_sync_limit(
    app: Any, client: httpx.AsyncClient
) -> None:
    """The screenshot case: thousands of matches, only a page loaded, no 5,000 refusal."""
    ids = await _insert_documents(app, SYNC_LIMIT + 5, title_prefix="Wide selection")
    preview = await _preview(
        client,
        selector={"filters": {"state": "all", "q": "Wide selection"}},
        action={"kind": "quality", "source_quality": "B"},
    )
    assert preview.status_code == 201, preview.text
    body = preview.json()
    assert body["matched"] == len(ids)
    assert body["eligible"] == len(ids)
    assert body["mode"] == "background"

    # A document that starts matching after the preview must not join the confirmed set.
    late = (await _insert_documents(app, 1, title_prefix="Wide selection late"))[0]
    started = await client.post(f"/v1/documents/bulk/actions/{body['id']}/start")
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "queued"

    await _run_next_bulk_job(app)
    finished = await client.get(f"/v1/documents/bulk/actions/{body['id']}")
    assert finished.status_code == 200, finished.text
    result = finished.json()
    assert result["status"] == "completed"
    assert result["changed"] == len(ids)
    assert result["matched"] == len(ids)

    async with app.state.db.session_factory() as session:
        rows = (await session.execute(select(Document).where(Document.id.in_(ids)))).scalars().all()
        assert {row.source_quality for row in rows} == {"B"}
        late_document = await session.get(Document, late)
        assert late_document is not None and late_document.source_quality == "D"
        summary = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.action == "document_quality_bulk_changed",
                    AuditLog.detail["bulk_action_id"].astext == body["id"],
                )
            )
        ).scalar_one()
        assert summary.detail["changed"] == len(ids)


@pytest.mark.asyncio
async def test_visible_selection_leaves_unloaded_matches_alone(
    app: Any, client: httpx.AsyncClient
) -> None:
    await _insert_documents(app, 3, title_prefix="Visible selection")
    queue = await client.get(
        "/v1/review/queue",
        params={"state": "all", "q": "Visible selection", "limit": 2},
    )
    assert queue.status_code == 200, queue.text
    visible_ids = [item["id"] for item in queue.json()["data"]]
    assert len(visible_ids) == 2

    preview = await _preview(
        client,
        selector={"document_ids": visible_ids},
        action={"kind": "quality", "source_quality": "A"},
    )
    assert preview.status_code == 201, preview.text
    assert preview.json()["matched"] == 2
    assert preview.json()["mode"] == "immediate"
    started = await client.post(f"/v1/documents/bulk/actions/{preview.json()['id']}/start")
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "completed"

    async with app.state.db.session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(Document).where(Document.title.ilike("Visible selection%"))
                )
            )
            .scalars()
            .all()
        )
        assert sum(row.source_quality == "A" for row in rows) == 2
        assert sum(row.source_quality == "D" for row in rows) == 1


@pytest.mark.asyncio
async def test_redistribution_change_requires_a_reason_and_only_narrows_imports(
    app: Any, client: httpx.AsyncClient
) -> None:
    local = (
        await _insert_documents(app, 1, title_prefix="Local share", redistribution="metadata_only")
    )[0]
    imported = (
        await _insert_documents(
            app,
            1,
            title_prefix="Imported share",
            redistribution="excerpts_only",
            via_instance_id="inst_peer",
        )
    )[0]

    widened = await _preview(
        client,
        selector={"document_ids": [imported]},
        action={
            "kind": "redistribution",
            "redistribution": "full_text",
            "reason": "Should not widen",
        },
    )
    assert widened.status_code == 201, widened.text
    assert widened.json()["eligible"] == 0
    assert widened.json()["skipped_reasons"] == {"imported_narrowing": 1}

    narrowed = await _preview(
        client,
        selector={"document_ids": [imported]},
        action={
            "kind": "redistribution",
            "redistribution": "metadata_only",
            "reason": "Metadata only in this instance",
        },
    )
    assert narrowed.status_code == 201, narrowed.text
    assert narrowed.json()["eligible"] == 1
    started = await client.post(f"/v1/documents/bulk/actions/{narrowed.json()['id']}/start")
    assert started.status_code == 200, started.text
    assert started.json()["changed"] == 1

    local_preview = await _preview(
        client,
        selector={"document_ids": [local]},
        action={
            "kind": "redistribution",
            "redistribution": "excerpts_only",
            "reason": "Quotes may be shared",
        },
    )
    assert local_preview.json()["eligible"] == 1
    await client.post(f"/v1/documents/bulk/actions/{local_preview.json()['id']}/start")

    async with app.state.db.session_factory() as session:
        assert (await session.get(Document, imported)).redistribution == "metadata_only"
        assert (await session.get(Document, local)).redistribution == "excerpts_only"
        audits = (
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.action == "document_redistribution_changed")
                )
            )
            .scalars()
            .all()
        )
        assert {audit.detail["reason"] for audit in audits} == {
            "Metadata only in this instance",
            "Quotes may be shared",
        }


@pytest.mark.asyncio
async def test_a_confirmed_preview_skips_documents_that_changed_before_their_turn(
    app: Any, client: httpx.AsyncClient
) -> None:
    document_id = (
        await _insert_documents(app, 1, title_prefix="Changed after preview", state="ready")
    )[0]
    preview = await _preview(
        client,
        selector={"document_ids": [document_id]},
        action={"kind": "delete"},
    )
    assert preview.status_code == 201, preview.text
    assert preview.json()["eligible"] == 1

    async with app.state.db.session_factory() as session:
        document = await session.get(Document, document_id)
        document.state = "approved"
        await session.commit()
    started = await client.post(f"/v1/documents/bulk/actions/{preview.json()['id']}/start")
    assert started.status_code == 200, started.text
    assert started.json()["changed"] == 0
    assert started.json()["skipped_reasons"] == {"invalid_state": 1}
    async with app.state.db.session_factory() as session:
        assert (await session.get(Document, document_id)).deleted is False


@pytest.mark.asyncio
async def test_a_preview_starts_once_and_expires_without_touching_documents(
    app: Any, client: httpx.AsyncClient
) -> None:
    document_id = (await _insert_documents(app, 1, title_prefix="Start once", state="ready"))[0]
    preview = await _preview(
        client,
        selector={"document_ids": [document_id]},
        action={"kind": "delete"},
    )
    action_id = preview.json()["id"]
    first = await client.post(f"/v1/documents/bulk/actions/{action_id}/start")
    assert first.status_code == 200
    second = await client.post(f"/v1/documents/bulk/actions/{action_id}/start")
    assert second.status_code == 409

    expired_document = (
        await _insert_documents(app, 1, title_prefix="Expired preview", state="ready")
    )[0]
    expired = await _preview(
        client,
        selector={"document_ids": [expired_document]},
        action={"kind": "delete"},
    )
    async with app.state.db.session_factory() as session:
        row = await session.get(DocumentBulkAction, expired.json()["id"])
        row.preview_expires_at = utcnow() - timedelta(minutes=1)
        await session.commit()
    refused = await client.post(f"/v1/documents/bulk/actions/{expired.json()['id']}/start")
    assert refused.status_code == 410
    async with app.state.db.session_factory() as session:
        assert (await session.get(Document, expired_document)).deleted is False


@pytest.mark.asyncio
async def test_a_background_action_pauses_when_review_permission_is_lost(
    app: Any, client: httpx.AsyncClient
) -> None:
    ids = await _insert_documents(app, SYNC_LIMIT + 1, title_prefix="Paused batch")
    preview = await _preview(
        client,
        selector={"filters": {"state": "all", "q": "Paused batch"}},
        action={"kind": "quality", "source_quality": "C"},
    )
    action_id = preview.json()["id"]
    await client.post(f"/v1/documents/bulk/actions/{action_id}/start")

    async with app.state.db.session_factory() as session:
        user = (await session.execute(select(User).limit(1))).scalar_one()
        original_permissions = list(user.permissions or [])
        original_roles = list(user.roles or [])
        user.permissions = []
        user.roles = []
        await session.commit()
    await _run_next_bulk_job(app)

    async with app.state.db.session_factory() as session:
        user = (await session.execute(select(User).limit(1))).scalar_one()
        user.permissions = original_permissions
        user.roles = original_roles
        await session.commit()
        before = int(
            (
                await session.execute(
                    select(func.count(Document.id)).where(
                        Document.id.in_(ids), Document.source_quality == "C"
                    )
                )
            ).scalar_one()
        )
        assert before == 0

    paused = await client.get(f"/v1/documents/bulk/actions/{action_id}")
    assert paused.status_code == 200, paused.text
    assert paused.json()["status"] == "paused"
    assert paused.json()["failed"] == 0

    retried = await client.post(f"/v1/documents/bulk/actions/{action_id}/retry")
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "queued"
    await _run_next_bulk_job(app)
    finished = await client.get(f"/v1/documents/bulk/actions/{action_id}")
    assert finished.json()["status"] == "completed"
    assert finished.json()["changed"] == len(ids)


@pytest.mark.asyncio
async def test_the_worker_dispatches_a_queued_bulk_action(
    app: Any,
    client: httpx.AsyncClient,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The job kind is wired into the real worker, not only callable as a service."""
    import app.services.bulk_actions as bulk_actions

    monkeypatch.setattr(bulk_actions, "SYNC_LIMIT", 0)
    ids = await _insert_documents(app, 2, title_prefix="Worker dispatch")
    preview = await _preview(
        client,
        selector={"filters": {"state": "all", "q": "Worker dispatch"}},
        action={"kind": "quality", "source_quality": "A"},
    )
    assert preview.json()["mode"] == "background"
    started = await client.post(f"/v1/documents/bulk/actions/{preview.json()['id']}/start")
    assert started.json()["status"] == "queued"

    database = Database(settings)
    try:
        for _ in range(10):
            finished = await client.get(f"/v1/documents/bulk/actions/{preview.json()['id']}")
            if finished.json()["status"] == "completed":
                break
            assert await run_once(database, settings, "worker:bulk-test") is True
    finally:
        await database.dispose()
    finished = await client.get(f"/v1/documents/bulk/actions/{preview.json()['id']}")
    assert finished.json()["status"] == "completed"
    assert finished.json()["changed"] == len(ids)
