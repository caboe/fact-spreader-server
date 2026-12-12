"""LightRAG track status: an index job waits for its own document, not the queue."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from app.retrieval.lightrag import LightRAGClient, LightRAGError
from pydantic import SecretStr


def _client(handler: Any) -> LightRAGClient:
    settings = SimpleNamespace(
        lightrag_base_url="http://lightrag.test",
        lightrag_api_key=SecretStr("test-key"),
        lightrag_timeout_seconds=1.0,
        lightrag_top_k=10,
        lightrag_chunk_top_k=5,
    )
    return LightRAGClient(settings, transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def _track(*statuses: str, error: str | None = None) -> dict[str, Any]:
    return {
        "track_id": "track-1",
        "documents": [
            {
                "id": f"doc-{index}",
                "status": status,
                "file_path": "doc_1@v1",
                "error_msg": error if status == "failed" else None,
            }
            for index, status in enumerate(statuses)
        ],
        "total_count": len(statuses),
    }


@pytest.mark.asyncio
async def test_an_insert_is_not_done_before_its_track_appears() -> None:
    """Prevents an index job from finishing in milliseconds while LightRAG still queues it.

    ``POST /documents/text`` schedules a background task; the track can be empty right
    after the response. The old global wait saw an empty document list and returned.
    """
    responses = iter([_track(), _track("processed")])
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json=next(responses))

    await _client(handler).wait_until_track_processed("track-1", timeout_seconds=1, interval=0.001)
    assert calls == ["/documents/track_status/track-1"] * 2


@pytest.mark.parametrize("state", ["pending", "parsing", "analyzing", "preprocessed", "processing"])
@pytest.mark.asyncio
async def test_every_state_before_processed_keeps_the_wait_open(state: str) -> None:
    """Prevents a job from marking a document indexed while LightRAG is still parsing it."""
    responses = iter([_track(state), _track("processed")])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=next(responses))

    await _client(handler).wait_until_track_processed("track-1", timeout_seconds=1, interval=0.001)


@pytest.mark.asyncio
async def test_a_processed_track_does_not_read_the_global_document_list() -> None:
    """Prevents one stale document from blocking a worker for another document."""
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json=_track("processed"))

    await _client(handler).wait_until_track_processed("track-1", timeout_seconds=1, interval=0.001)
    assert paths == ["/documents/track_status/track-1"]


@pytest.mark.asyncio
async def test_a_failed_track_fails_the_wait_and_keeps_its_error() -> None:
    """Prevents a failed LightRAG document from being marked indexed."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_track("failed", error="extraction failed"))

    with pytest.raises(LightRAGError, match="extraction failed"):
        await _client(handler).wait_until_track_processed(
            "track-1", timeout_seconds=1, interval=0.001
        )


@pytest.mark.asyncio
async def test_a_track_that_never_appears_does_not_count_as_done() -> None:
    """A silently failed background enqueue must not mark the document indexed."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_track())

    with pytest.raises(LightRAGError, match="did not finish indexing"):
        await _client(handler).wait_until_track_processed(
            "track-1", file_source="doc_1@v1", timeout_seconds=0.01, interval=0.001
        )


@pytest.mark.asyncio
async def test_insert_text_returns_the_track_id_used_for_waiting() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/documents/text"
        return httpx.Response(200, json={"status": "success", "track_id": "track-abc"})

    assert await _client(handler).insert_text(content="body", file_source="doc_1@v1") == "track-abc"


@pytest.mark.asyncio
async def test_insert_text_requires_the_track_id_used_for_waiting() -> None:
    """Without a track id the caller cannot know which document to wait for."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "success"})

    with pytest.raises(LightRAGError, match="track id"):
        await _client(handler).insert_text(content="body", file_source="doc_1@v1")


@pytest.mark.asyncio
async def test_insert_text_waits_for_a_finishing_delete_before_retrying() -> None:
    """Prevents the clean-before-insert retry from failing while delete still owns the slot.

    LightRAG removes the source from ``GET /documents`` before its background delete clears
    ``pipeline_status['destructive_busy']``. The old code polled only the document list and
    inserted into that window, which LightRAG rejects with HTTP 409.
    """
    posts = 0
    health: list[bool] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal posts
        if request.url.path == "/documents/text":
            posts += 1
            if posts == 1:
                return httpx.Response(
                    409,
                    json={
                        "detail": "Pipeline is clearing or deleting documents. "
                        "Wait for the running job to finish before submitting new work."
                    },
                )
            return httpx.Response(200, json={"status": "success", "track_id": "track-abc"})
        if request.url.path == "/health":
            health.append(True)
            return httpx.Response(200, json={"pipeline_destructive_busy": len(health) == 1})
        raise AssertionError(f"unexpected path {request.url.path}")

    track_id = await _client(handler).insert_text(
        content="body", file_source="doc_1@v1", timeout_seconds=1, retry_interval=0.001
    )

    assert track_id == "track-abc"
    assert posts == 2
    assert len(health) == 2


@pytest.mark.asyncio
async def test_insert_text_does_not_retry_a_same_name_conflict() -> None:
    """A real duplicate must fail instead of waiting for a delete that is not running."""
    posts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal posts
        assert request.url.path == "/documents/text"
        posts += 1
        return httpx.Response(
            409,
            json={
                "detail": "Document storage already contains 'doc_1@v1' "
                "(Status: processed). Delete the existing record before re-inserting."
            },
        )

    with pytest.raises(LightRAGError) as excinfo:
        await _client(handler).insert_text(
            content="body", file_source="doc_1@v1", timeout_seconds=1, retry_interval=0.001
        )
    # The transient markers are still available for the retry decision, but the generic
    # message (the part that can reach job.error) does not carry the response body.
    assert "already contains" in excinfo.value.provider_detail
    assert "already contains" not in str(excinfo.value)
    assert posts == 1


@pytest.mark.asyncio
async def test_wait_until_inserts_allowed_gives_up_when_the_delete_never_finishes() -> None:
    """A stuck destructive job must not hold the worker forever."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/health"
        return httpx.Response(200, json={"pipeline_destructive_busy": True})

    assert (
        await _client(handler).wait_until_inserts_allowed(timeout_seconds=0.01, interval=0.001)
        is False
    )


@pytest.mark.asyncio
async def test_delete_by_file_source_retries_after_a_busy_response() -> None:
    """Prevents a withdrawal or restart from leaving the old source behind.

    The delete endpoint answers HTTP 200 with ``status: busy`` while another insert is
    processing. The old client returned that as success, so the caller then inserted the
    same source and LightRAG rejected it as a duplicate.
    """
    deletes = 0
    health: list[bool] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal deletes
        if request.url.path == "/documents/paginated":
            return httpx.Response(
                200,
                json={
                    "documents": [{"id": "internal-1", "file_path": "doc_1@v1"}],
                    "pagination": {"has_next": False, "page": 1},
                    "status_counts": {},
                },
            )
        if request.url.path == "/documents/delete_document":
            deletes += 1
            if deletes == 1:
                return httpx.Response(200, json={"status": "busy", "message": "Pipeline is busy"})
            return httpx.Response(200, json={"status": "deletion_started"})
        if request.url.path == "/health":
            health.append(True)
            return httpx.Response(
                200,
                json={
                    "pipeline_busy": len(health) == 1,
                    "pipeline_scanning": False,
                    "pipeline_pending_enqueues": 0,
                },
            )
        raise AssertionError(f"unexpected path {request.url.path}")

    deleted = await _client(handler).delete_by_file_source(
        ["doc_1@v1"], timeout_seconds=1, retry_interval=0.001
    )

    assert deleted == 1
    assert deletes == 2
    assert len(health) == 2


@pytest.mark.asyncio
async def test_delete_by_file_source_fails_when_a_busy_pipeline_never_finishes() -> None:
    """A stuck pipeline must fail the delete instead of pretending it succeeded."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/documents/paginated":
            return httpx.Response(
                200,
                json={
                    "documents": [{"id": "internal-1", "file_path": "doc_1@v1"}],
                    "pagination": {"has_next": False, "page": 1},
                    "status_counts": {},
                },
            )
        if request.url.path == "/documents/delete_document":
            return httpx.Response(200, json={"status": "busy"})
        if request.url.path == "/health":
            return httpx.Response(200, json={"pipeline_busy": True})
        raise AssertionError(f"unexpected path {request.url.path}")

    with pytest.raises(LightRAGError, match="stayed busy"):
        await _client(handler).delete_by_file_source(
            ["doc_1@v1"], timeout_seconds=0.01, retry_interval=0.001
        )


@pytest.mark.asyncio
async def test_delete_by_file_source_finds_a_document_on_a_later_page() -> None:
    """The paginated list must be followed; stopping at page one would miss the source."""
    pages: list[int] = []
    deletes: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/documents/paginated":
            body = json.loads(request.content)
            pages.append(int(body["page"]))
            if body["page"] == 1:
                return httpx.Response(
                    200,
                    json={
                        "documents": [{"id": "other", "file_path": "doc_2@v1"}],
                        "pagination": {"has_next": True, "page": 1},
                        "status_counts": {},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "documents": [{"id": "internal-1", "file_path": "doc_1@v1"}],
                    "pagination": {"has_next": False, "page": 2},
                    "status_counts": {},
                },
            )
        if request.url.path == "/documents/delete_document":
            deletes.append(json.loads(request.content)["doc_ids"])
            return httpx.Response(200, json={"status": "deletion_started"})
        raise AssertionError(f"unexpected path {request.url.path}")

    deleted = await _client(handler).delete_by_file_source(["doc_1@v1"])

    assert deleted == 1
    assert pages == [1, 2]
    assert deletes == [["internal-1"]]


@pytest.mark.asyncio
async def test_the_old_document_list_shape_is_still_read() -> None:
    """An older LightRAG build has no paginated route; the legacy list still works."""
    posts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/documents/paginated":
            posts.append(request.url.path)
            return httpx.Response(405, json={"detail": "Method Not Allowed"})
        if request.url.path == "/documents":
            return httpx.Response(
                200,
                json={"statuses": {"processed": [{"id": "internal-1", "file_path": "doc_1@v1"}]}},
            )
        if request.url.path == "/documents/delete_document":
            return httpx.Response(200, json={"status": "deletion_started"})
        raise AssertionError(f"unexpected path {request.url.path}")

    assert await _client(handler).delete_by_file_source(["doc_1@v1"]) == 1
    assert posts == ["/documents/paginated"]
