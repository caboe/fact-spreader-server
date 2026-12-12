"""Stock LightRAG HTTP client (PURPOSE §3.1, AGENTS.md invariant 7).

Only documented HTTP endpoints are used. Answer generation (``/query``,
``/query/stream``) is forbidden by construction: retrieval goes through
``POST /query/data`` and returns chunks, entities and relations, so the gate and the
citations stay in our code.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from app.core.config import Settings
from app.core.http import CircuitOpenError, OutboundHTTP

FORBIDDEN_PATHS = ("/query", "/query/stream")


class LightRAGError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        provider_detail: str = "",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        # The response body is kept for the internal 409 retry decision only; the message
        # (which reaches job.error and HTTP responses) never contains it (retest low).
        self.provider_detail = provider_detail


# FastAPI returns the reason as ``detail``. Only these two 409s are transient: LightRAG is
# still tearing down another document or classifying a scan. A same-name conflict is a
# real duplicate and must reach the caller unchanged.
_TRANSIENT_INSERT_CONFLICTS = (
    "Document scan is classifying files",
    "Pipeline is clearing or deleting documents",
)


@dataclass(frozen=True)
class RetrievalChunk:
    content: str
    file_path: str | None
    chunk_id: str | None = None
    score: float | None = None
    order: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RetrievalResult:
    chunks: list[RetrievalChunk]
    entities: list[dict[str, Any]] = field(default_factory=list)
    relationships: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


class LightRAGClient:
    def __init__(self, settings: Settings, *, transport: Any = None) -> None:
        self._base = settings.lightrag_base_url.rstrip("/")
        self._key = settings.lightrag_api_key.get_secret_value()
        self._http = OutboundHTTP(
            timeout=settings.lightrag_timeout_seconds,
            retries=1,
            transport=transport,
        )
        self._top_k = settings.lightrag_top_k
        self._chunk_top_k = settings.lightrag_chunk_top_k
        self.calls: list[tuple[str, str]] = []

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["X-API-Key"] = self._key
        return headers

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if path in FORBIDDEN_PATHS or path.startswith("/query/stream"):
            raise LightRAGError(f"{path} is answer generation and is never called")
        self.calls.append((method.upper(), path))
        try:
            response = await self._http.request(
                method,
                f"{self._base}{path}",
                headers=self._headers(),
                **kwargs,
            )
        except CircuitOpenError as exc:
            # The retest found this escaping as a 500 and aborting whole batches.
            raise LightRAGError("LightRAG is temporarily unavailable.", status_code=503) from exc
        if response.status_code >= 400:
            # Never copy the service response body into an error that can reach job.error
            # or the API; it may contain retrieved text (retest low finding).
            raise LightRAGError(
                f"LightRAG {method} {path} returned HTTP {response.status_code}.",
                status_code=response.status_code,
                provider_detail=response.text[:300],
            )
        if not response.content:
            return {}
        try:
            payload = response.json()
        except ValueError as exc:
            raise LightRAGError(f"LightRAG returned non-JSON for {path}") from exc
        if not isinstance(payload, dict):
            raise LightRAGError(f"LightRAG returned a non-object for {path}")
        return payload

    async def health(self) -> bool:
        try:
            payload = await self._request("GET", "/health")
        except Exception:
            return False
        return str(payload.get("status", "")).lower() in {"healthy", "ok", "up"} or bool(payload)

    async def insert_text(
        self,
        *,
        content: str,
        file_source: str,
        title: str | None = None,
        timeout_seconds: float = 300.0,
        retry_interval: float = 0.5,
    ) -> str:
        """Insert one document, waiting out LightRAG's transient delete/scan 409s.

        ``DELETE /documents/delete_document`` runs in the background. It removes the
        source from the document list before it clears ``destructive_busy``, so polling
        that list alone still races: the next insert gets a 409 until the delete releases
        its exclusive slot. Waiting on ``GET /health`` and retrying only the transient
        variants closes that window. The same-name 409 is not retried.
        """
        body: dict[str, Any] = {"text": content, "file_source": file_source}
        if title:
            body["description"] = title
        deadline = time.monotonic() + timeout_seconds
        while True:
            try:
                payload = await self._request("POST", "/documents/text", json=body)
                break
            except LightRAGError as exc:
                detail = exc.provider_detail or str(exc)
                if exc.status_code != 409 or not any(
                    marker in detail for marker in _TRANSIENT_INSERT_CONFLICTS
                ):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                await asyncio.sleep(retry_interval)
                allowed = await self.wait_until_inserts_allowed(
                    timeout_seconds=remaining, interval=retry_interval
                )
                if not allowed:
                    raise LightRAGError(
                        "LightRAG kept rejecting inserts after its delete/scan timeout"
                    ) from exc
        track_id = payload.get("track_id")
        if not isinstance(track_id, str) or not track_id:
            raise LightRAGError("LightRAG accepted the insert without returning a track id")
        return track_id

    async def wait_until_inserts_allowed(
        self, *, timeout_seconds: float = 300.0, interval: float = 0.5
    ) -> bool:
        """Wait until no destructive LightRAG job owns the pipeline slot.

        ``/health`` exposes ``pipeline_destructive_busy``. Older LightRAG builds do not
        send the field; treating it as false preserves the previous behaviour. A scan's
        classification window is not exposed there, so a 409 from that window is handled
        by the bounded retry in :meth:`insert_text`.
        """
        deadline = time.monotonic() + timeout_seconds
        while True:
            payload = await self._request("GET", "/health")
            if not payload.get("pipeline_destructive_busy"):
                return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(interval)

    async def _document_page(self, page: int) -> dict[str, Any]:
        """One page of LightRAG's document list.

        v1.5 moved the list from GET /documents (now a delete-all route) to the paginated
        POST /documents/paginated. An older build answers 404/405 there, so the first page
        falls back to the old route and the caller parses its statuses shape.
        """
        try:
            return await self._request(
                "POST",
                "/documents/paginated",
                json={
                    "page": page,
                    "page_size": 200,
                    "sort_field": "file_path",
                    "sort_direction": "asc",
                },
            )
        except LightRAGError as exc:
            if page == 1 and exc.status_code in {404, 405}:
                return await self._request("GET", "/documents")
            raise

    async def documents(self) -> list[dict[str, Any]]:
        """Every stored document, across pages, in either LightRAG response shape."""
        payload = await self._document_page(1)
        documents = payload.get("documents")
        if isinstance(documents, list):
            result = [entry for entry in documents if isinstance(entry, dict)]
            pagination = payload.get("pagination") or {}
            page = 1
            while isinstance(pagination, dict) and pagination.get("has_next"):
                page += 1
                payload = await self._document_page(page)
                documents = payload.get("documents")
                if not isinstance(documents, list):
                    break
                result.extend(entry for entry in documents if isinstance(entry, dict))
                pagination = payload.get("pagination") or {}
            return result
        statuses = payload.get("statuses") or {}
        if not isinstance(statuses, dict):
            return []
        legacy: list[dict[str, Any]] = []
        for entries in statuses.values():
            for entry in entries or []:
                if isinstance(entry, dict):
                    legacy.append(entry)
        return legacy

    async def document_status(self) -> dict[str, Any]:
        """A normalized list for callers that expect the old statuses envelope."""
        return {"documents": await self.documents()}

    async def track_status(self, track_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/documents/track_status/{quote(track_id, safe='')}")

    async def delete_documents(self, doc_ids: list[str]) -> dict[str, Any]:
        return await self._request(
            "DELETE", "/documents/delete_document", json={"doc_ids": doc_ids}
        )

    async def delete_by_file_source(
        self,
        file_sources: list[str],
        *,
        timeout_seconds: float = 300.0,
        retry_interval: float = 0.5,
    ) -> int:
        """Delete stored documents whose ``file_path`` is one of our ``doc@v`` sources.

        LightRAG's delete endpoint addresses its internal document id, not the file
        source; passing the source silently deletes nothing (it answers 200 with a
        warning). Resolve the ids first so a withdrawal or re-index really removes the
        old index entry.

        A lightrag delete can answer ``status: busy`` while another insert is processing.
        Retrying it is required: treating that response as success leaves the old source
        in place, and the clean-before-insert path then fails on a same-name conflict.
        """
        wanted = set(file_sources)
        if not wanted:
            return 0
        deadline = time.monotonic() + timeout_seconds
        while True:
            documents = await self.documents()
            ids = [
                str(entry["id"])
                for entry in documents
                if entry.get("file_path") in wanted or entry.get("id") in wanted
            ]
            if not ids:
                return 0
            result = await self.delete_documents(ids)
            if str(result.get("status") or "").lower() != "busy":
                return len(ids)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LightRAGError("LightRAG stayed busy and did not accept the delete")
            await asyncio.sleep(retry_interval)
            if not await self.wait_until_pipeline_idle(
                timeout_seconds=remaining, interval=retry_interval
            ):
                raise LightRAGError("LightRAG stayed busy and did not accept the delete")

    async def wait_until_pipeline_idle(
        self, *, timeout_seconds: float = 300.0, interval: float = 0.5
    ) -> bool:
        """Wait until LightRAG accepts a destructive operation.

        ``/health`` reports the same flags the delete endpoint checks before it reserves
        its slot. Older LightRAG builds omit them; an absent field is treated as idle.
        """
        deadline = time.monotonic() + timeout_seconds
        while True:
            payload = await self._request("GET", "/health")
            busy = any(
                payload.get(field)
                for field in ("pipeline_busy", "pipeline_scanning", "pipeline_destructive_busy")
            )
            pending = int(payload.get("pipeline_pending_enqueues") or 0)
            if not busy and pending == 0:
                return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(interval)

    async def wait_until_sources_absent(
        self, file_sources: list[str], *, timeout_seconds: float = 300.0
    ) -> bool:
        """Wait until LightRAG's asynchronous deletion no longer lists our sources.

        The delete endpoint returns before the clearing pipeline has finished; inserting
        the same file source in that window is rejected with a 409. Polling the document
        list closes that race without sleeping a fixed time.
        """
        wanted = set(file_sources)
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            documents = await self.documents()
            if not any(entry.get("file_path") in wanted for entry in documents):
                return True
            await asyncio.sleep(0.5)
        return False

    async def query_data(
        self,
        query: str,
        *,
        high_level_keywords: list[str] | None = None,
        low_level_keywords: list[str] | None = None,
        top_k: int | None = None,
        chunk_top_k: int | None = None,
        mode: str = "mix",
    ) -> RetrievalResult:
        body: dict[str, Any] = {
            "query": query,
            "mode": mode,
            "top_k": top_k or self._top_k,
            "chunk_top_k": chunk_top_k or self._chunk_top_k,
            "only_need_context": True,
            "enable_rerank": False,
        }
        if high_level_keywords:
            body["hl_keywords"] = high_level_keywords
        if low_level_keywords:
            body["ll_keywords"] = low_level_keywords
        payload = await self._request("POST", "/query/data", json=body)
        return _parse_retrieval(payload)

    async def wait_until_track_processed(
        self,
        track_id: str,
        *,
        file_source: str | None = None,
        timeout_seconds: float = 900.0,
        interval: float = 3.0,
    ) -> None:
        """Wait until the document inserted under ``track_id`` is really processed.

        ``POST /documents/text`` returns before its background task has enqueued the
        document, so an empty track immediately after the insert is *not* idle. Polling the
        global document list instead was wrong twice: it treated the empty list as done
        (a job could finish in milliseconds while LightRAG processed the document later),
        and one stale document blocked every worker waiting for the queue.

        A track that never appears, or whose document ends in ``failed``, raises
        ``LightRAGError``. Callers must not mark a document indexed in either case.
        """
        target = file_source or track_id
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            payload = await self.track_status(track_id)
            documents = [
                entry for entry in (payload.get("documents") or []) if isinstance(entry, dict)
            ]
            if documents:
                states = [str(entry.get("status") or "").lower() for entry in documents]
                if "failed" in states:
                    detail = next(
                        (
                            str(entry.get("error_msg") or "")
                            for entry in documents
                            if str(entry.get("status") or "").lower() == "failed"
                        ),
                        "",
                    )
                    raise LightRAGError(
                        f"LightRAG failed to index {target}: "
                        f"{detail[:300] or 'no error detail returned'}"
                    )
                if all(state == "processed" for state in states):
                    return
            await asyncio.sleep(interval)
        raise LightRAGError(
            f"LightRAG did not finish indexing {target} within {timeout_seconds:.0f}s"
        )


def _parse_retrieval(payload: dict[str, Any]) -> RetrievalResult:
    nested = payload.get("data")
    data: dict[str, Any] = nested if isinstance(nested, dict) else payload
    chunks: list[RetrievalChunk] = []
    for position, item in enumerate(data.get("chunks") or []):
        if isinstance(item, str):
            if item.strip():
                chunks.append(RetrievalChunk(content=item, file_path=None, order=position))
            continue
        if not isinstance(item, dict):
            continue
        content = item.get("content") or item.get("text") or ""
        if not isinstance(content, str) or not content.strip():
            continue
        chunks.append(
            RetrievalChunk(
                content=content,
                file_path=item.get("file_path") or item.get("file_source"),
                chunk_id=item.get("chunk_id") or item.get("id"),
                score=_as_float(item.get("score") or item.get("similarity")),
                order=item.get("chunk_order_index")
                if isinstance(item.get("chunk_order_index"), int)
                else position,
                raw=item,
            )
        )
    return RetrievalResult(
        chunks=chunks,
        entities=[item for item in (data.get("entities") or []) if isinstance(item, dict)],
        relationships=[
            item for item in (data.get("relationships") or []) if isinstance(item, dict)
        ],
        raw=payload,
    )


def _as_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
