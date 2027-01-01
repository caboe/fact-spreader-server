"""LightRAG-compatible POST /query contract: body, format, CORS, routing (§5.5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from app.contracts.api import LightRAGQueryRequest, RawRetrievalResponse
from app.core.cors import TokenCorsMiddleware
from app.services.raw_retrieval import format_passages_context
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

ROOT = Path(__file__).resolve().parents[3]


def test_lightrag_query_request_accepts_long_queries_and_stock_client_options() -> None:
    """Browser selections routinely exceed 2000 chars; stock clients send extra query fields."""
    parsed = LightRAGQueryRequest.model_validate(
        {
            "query": "x" * 8_000,
            "mode": "hybrid",
            "top_k": 5,
            "hl_keywords": ["rent"],
            "ll_keywords": ["income"],
            "only_need_context": True,
            "response_type": "Multiple Paragraphs",
            "stream": False,
        }
    )
    assert len(parsed.query) == 8_000
    assert parsed.mode == "hybrid"
    assert parsed.top_k == 5
    assert set(parsed.model_dump()) == {"query", "mode", "top_k", "chunk_top_k"}


def test_lightrag_query_request_rejects_empty_query_and_unknown_mode() -> None:
    with pytest.raises(ValidationError):
        LightRAGQueryRequest(query="")
    with pytest.raises(ValidationError):
        LightRAGQueryRequest.model_validate({"query": "ok", "mode": "semantic"})


def test_format_passages_context_renders_cited_passages_without_internal_fields() -> None:
    result = RawRetrievalResponse.model_validate(
        {
            "query": "housing",
            "mode": "hybrid",
            "top_k": 5,
            "chunk_top_k": 5,
            "relevance": {"floor": 0.4, "margin": 0.15},
            "documents": [
                {
                    "document": {
                        "id": "doc_internal_secretish_id",
                        "version": 3,
                        "title": "Wohnbericht 2026",
                        "publisher": "Statistisches Institut",
                        "publication_date": "2026-01-02",
                        "source_quality": "B",
                        "language": "de",
                        "url": "https://example.org/report",
                        "license": "CC-BY-4.0",
                        "redistribution": "metadata_only",
                    },
                    "chunks": [
                        {"content": "Mieten stiegen schneller als Einkommen."},
                        {"content": ""},
                        {"content": "Besonders im Ballungsraum."},
                    ],
                }
            ],
        }
    )
    text = format_passages_context(result)
    assert "Mieten stiegen schneller als Einkommen." in text
    assert "Besonders im Ballungsraum." in text
    assert "Wohnbericht 2026" in text
    assert "https://example.org/report" in text
    assert "doc_internal_secretish_id" not in text
    assert "CC-BY-4.0" not in text
    assert "metadata_only" not in text

    empty = result.model_copy(update={"documents": []})
    assert format_passages_context(empty) == ""


def _cors_app(inner_cors_origin: str | None = None) -> Starlette:
    async def endpoint(request: Any) -> JSONResponse:
        headers = (
            {"Access-Control-Allow-Origin": inner_cors_origin}
            if inner_cors_origin is not None
            else {}
        )
        return JSONResponse({"ok": True}, headers=headers)

    inner = Starlette(routes=[Route("/{path:path}", endpoint, methods=["POST", "OPTIONS"])])
    return TokenCorsMiddleware(inner)


@pytest.mark.asyncio
async def test_query_cors_preflight_allows_unlisted_extension_origin_and_x_api_key() -> None:
    transport = httpx.ASGITransport(app=_cors_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.options(
            "/query",
            headers={
                "Origin": "chrome-extension://abcdefghijklmnop",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-api-key",
            },
        )
    assert response.status_code == 200
    assert response.headers.get_list("access-control-allow-origin") == ["*"]
    assert "x-api-key" in response.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in response.headers


@pytest.mark.asyncio
async def test_query_cors_post_emits_a_single_non_credentialed_star_header() -> None:
    # Even if the inner session CORS policy would have written its own header, only one remains.
    transport = httpx.ASGITransport(app=_cors_app("https://session.example"))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/query",
            json={"query": "test"},
            headers={"Origin": "moz-extension://11111111-2222-3333-4444-555555555555"},
        )
    assert response.status_code == 200
    assert response.headers.get_list("access-control-allow-origin") == ["*"]
    assert "access-control-allow-credentials" not in response.headers


@pytest.mark.asyncio
async def test_other_routes_keep_the_session_cors_policy() -> None:
    transport = httpx.ASGITransport(app=_cors_app("https://session.example"))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/v1/retrieval",
            json={"query": "test"},
            headers={"Origin": "https://unlisted.example"},
        )
    assert response.headers.get_list("access-control-allow-origin") == ["https://session.example"]


def test_caddy_proxies_query_to_backend_instead_of_the_spa_shell() -> None:
    """Without an explicit /query handle Caddy's SPA fallback answered POST /query with HTML 200."""
    config = (ROOT / "deploy" / "caddy" / "Caddyfile").read_text(encoding="utf-8")
    assert "@rag_query path /query /query/" in config
    block_start = config.index("handle @rag_query {")
    spa_start = config.index("\n\thandle {")
    assert block_start < spa_start
    block_end = config.index("\n\t}\n", block_start)
    block = config[block_start:block_end]
    assert "reverse_proxy backend:8000" in block
