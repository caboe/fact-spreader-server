"""Regressions for the pure-function halves of the security audit fixes.

Each test names the guarantee it protects: request-body caps (H5/H8), URL schemes (M13),
strict LightRAG source refs (H2) and the image format allowlist (H8).
"""

from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any

import pytest
from app.core.body_limit import (
    API_LIMIT,
    CHECK_LIMIT,
    DEFAULT_LIMIT,
    DOCUMENT_BATCH_LIMIT,
    BodyLimitMiddleware,
    limit_for_path,
)
from app.core.config import Settings
from app.core.urls import safe_http_url
from app.services.image_input import prepare_image
from app.services.input_reader import UrlFetchError
from app.services.source_refs import parse_source, parse_sources


def test_request_body_limits_match_the_published_endpoint_caps() -> None:
    assert limit_for_path("/api/auth/login") == API_LIMIT
    assert limit_for_path("/v1/documents") == DOCUMENT_BATCH_LIMIT
    assert limit_for_path("/v1/documents/batches") == DOCUMENT_BATCH_LIMIT
    assert limit_for_path("/v1/factcheck") == CHECK_LIMIT
    assert limit_for_path("/v1/claims") == DEFAULT_LIMIT


def _asgi_call(
    middleware: BodyLimitMiddleware,
    *,
    path: str,
    body: bytes,
    app: Any,
) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [(b"content-length", str(len(body)).encode("ascii"))],
    }
    asyncio.run(middleware(scope, receive, send))  # type: ignore[arg-type]
    return sent


def test_a_declared_oversized_body_is_rejected_before_the_route_runs() -> None:
    called = False

    async def app(scope: Any, receive: Any, send: Any) -> None:
        nonlocal called
        called = True

    middleware = BodyLimitMiddleware(app)
    sent = _asgi_call(middleware, path="/api/auth/login", body=b"x" * (API_LIMIT + 1), app=app)
    assert called is False
    assert sent[0]["status"] == 413
    assert (b"content-type", b"application/problem+json") in sent[0]["headers"]


def test_a_chunked_body_over_the_cap_is_rejected_while_it_streams() -> None:
    async def app(scope: Any, receive: Any, send: Any) -> None:
        while True:
            message = await receive()
            if not message.get("more_body", False):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = BodyLimitMiddleware(app)
    sent: list[dict[str, Any]] = []
    chunks = [b"x" * (API_LIMIT // 2)] * 4
    index = 0

    async def receive() -> dict[str, Any]:
        nonlocal index
        chunk = chunks[index]
        index += 1
        return {"type": "http.request", "body": chunk, "more_body": index < len(chunks)}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": "/api/auth/login", "headers": []}
    asyncio.run(middleware(scope, receive, send))  # type: ignore[arg-type]
    assert sent[0]["status"] == 413


def test_only_absolute_http_urls_are_accepted() -> None:
    assert safe_http_url("https://example.org/a") == "https://example.org/a"
    assert safe_http_url("http://example.org") == "http://example.org"
    assert safe_http_url(None) is None
    assert safe_http_url("  ") is None
    for bad in (
        "javascript:alert(1)",
        "file:///etc/passwd",
        "data:text/html,<script>alert(1)</script>",
        "//evil.example/a",
        "ftp://example.org/a",
        "https://example.org/\r\nSet-Cookie: x",
    ):
        with pytest.raises(ValueError):
            safe_http_url(bad)


def test_source_references_match_exactly_and_support_lightrag_joins() -> None:
    assert parse_source("doc_01J8ABC@v2") == ("doc_01J8ABC", 2)
    assert parse_source("xdoc_01J8ABC@v2") is None
    assert parse_source("doc_01J8ABC@v2extra") is None
    assert parse_sources("doc_1@v1<SEP>doc_2@v3") == [("doc_1", 1), ("doc_2", 3)]
    assert parse_sources("doc_1@v1<SEP>junk") == [("doc_1", 1)]
    assert parse_sources(None) == []


def _png() -> bytes:
    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (4, 4), "red").save(buffer, format="PNG")
    return buffer.getvalue()


def test_prepare_image_accepts_allowlisted_formats_and_rejects_others() -> None:
    settings = Settings()
    prepared = prepare_image(_png(), "image/png", settings)
    assert prepared.media_type == "image/png"
    assert prepared.width == 4 and prepared.height == 4

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (4, 4), "red").save(buffer, format="BMP")
    with pytest.raises(UrlFetchError):
        prepare_image(buffer.getvalue(), "image/bmp", settings)


def test_prepare_image_rejects_a_decompression_bomb_before_decoding() -> None:
    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (20_000, 20_000), "red").save(buffer, format="PNG")
    settings = Settings()
    settings.image_max_pixels = 1_000_000
    with pytest.raises(UrlFetchError):
        prepare_image(buffer.getvalue(), "image/png", settings)


def test_archive_input_redacts_context_metadata_and_blocked_text() -> None:
    from types import SimpleNamespace

    from app.api.v1.claims import _archive_input, _claim_text
    from app.services.auth import Principal

    row = SimpleNamespace(  # type: ignore[arg-type]
        moderation={"action": "allow"},
        statements=[],
        input={
            "type": "url",
            "text": "A claim.",
            "url": "https://social.example/post/1",
            "file_name": "Personalakte.pdf",
            "context": {"author": "Alice", "platform": "Mastodon", "post_id": "1"},
        },
    )
    payload = dict(row.input)
    member = Principal(
        user_id="usr_member",
        principal_id="usr_member",
        email="member@test.invalid",
        display_name="Member",
        permissions=frozenset({"claims:submit"}),
    )
    redacted = _archive_input(payload, row, member)  # type: ignore[arg-type]
    assert redacted["url"] is None
    assert redacted["file_name"] is None
    assert redacted["context"] == {"platform": "Mastodon", "post_id": "1"}
    assert redacted["text"] == "A claim."

    auditor = Principal(
        user_id="usr_auditor",
        principal_id="usr_auditor",
        email="auditor@test.invalid",
        display_name="Auditor",
        permissions=frozenset({"quality:read"}),
    )
    assert _archive_input(payload, row, auditor)["url"] == "https://social.example/post/1"

    blocked = SimpleNamespace(  # type: ignore[arg-type]
        moderation={"action": "block"}, statements=[], input=payload
    )
    hidden = _archive_input(payload, blocked, member)  # type: ignore[arg-type]
    assert hidden["text"] == ""
    assert hidden["url"] is None and hidden["context"] is None
    assert _claim_text(blocked) == ""  # type: ignore[arg-type]


def test_provider_base_urls_are_validated_and_external_hosts_need_https() -> None:
    from app.core.errors import AppError
    from app.services.registry import _validate_provider_base_url

    assert _validate_provider_base_url("https://api.example.org/v1", is_local=False) == (
        "https://api.example.org/v1"
    )
    assert _validate_provider_base_url("http://localhost:11434/v1", is_local=True) == (
        "http://localhost:11434/v1"
    )
    with pytest.raises(AppError):
        _validate_provider_base_url("http://api.example.org/v1", is_local=False)
    with pytest.raises(AppError):
        _validate_provider_base_url("javascript:alert(1)", is_local=False)
