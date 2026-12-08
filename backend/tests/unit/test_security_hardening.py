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
    DOCUMENT_UPLOAD_LIMIT,
    BodyLimitMiddleware,
    limit_for_path,
)
from app.core.config import Settings
from app.core.urls import safe_http_url
from app.services.image_input import prepare_image
from app.services.input_reader import UrlFetchError
from app.services.source_refs import parse_source, parse_sources


def test_request_body_limits_match_the_published_endpoint_caps() -> None:
    assert limit_for_path("/api/auth/login", "POST") == API_LIMIT
    assert limit_for_path("/v1/documents", "POST") == DOCUMENT_UPLOAD_LIMIT
    assert limit_for_path("/v1/documents/batches", "POST") == DOCUMENT_BATCH_LIMIT
    assert limit_for_path("/v1/factcheck", "POST") == CHECK_LIMIT
    # The large caps are scoped to the exact upload routes: a JSON PATCH under the same
    # prefix must stay at the default (retest H5a).
    assert limit_for_path("/v1/documents/doc_123", "PATCH") == DEFAULT_LIMIT
    assert limit_for_path("/v1/documents/batches/bch_1/retry", "POST") == DEFAULT_LIMIT
    assert limit_for_path("/v1/claims", "POST") == DEFAULT_LIMIT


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
    # The retest found author names embedded in context.messages text, so the whole
    # free-form context is withheld from callers without quality:read.
    assert redacted["context"] is None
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


def _capped_client(response: Any) -> Any:
    import httpx
    from app.core.http import OutboundHTTP

    return OutboundHTTP(
        timeout=2.0, retries=0, transport=httpx.MockTransport(lambda _request: response)
    )


def _streamed(payload: bytes, *, encoding: str | None = None) -> Any:
    import httpx

    headers = {"content-encoding": encoding} if encoding else {}
    return httpx.Response(200, headers=headers, stream=httpx.ByteStream(payload))


def test_the_capped_reader_decodes_one_gzip_layer_and_identity() -> None:
    import gzip

    raw = b"<html>zipped body</html>"
    http = _capped_client(_streamed(gzip.compress(raw), encoding="gzip"))
    _status, _headers, body = asyncio.run(
        http.request_capped("GET", "http://example.test/", max_bytes=10_000)
    )
    assert body == raw

    plain = _capped_client(_streamed(b"plain body"))
    _status, _headers, body = asyncio.run(
        plain.request_capped("GET", "http://example.test/", max_bytes=10_000)
    )
    assert body == b"plain body"


def test_the_capped_reader_refuses_stacked_content_encoding() -> None:
    import gzip

    from app.core.http import UnsupportedContentEncoding

    # Retest H5b: gzip,gzip would otherwise be decoded twice before the cap applies.
    stacked = gzip.compress(gzip.compress(b"<html>x</html>"))
    http = _capped_client(_streamed(stacked, encoding="gzip, gzip"))
    with pytest.raises(UnsupportedContentEncoding):
        asyncio.run(http.request_capped("GET", "http://example.test/", max_bytes=10_000))


def test_the_capped_reader_stops_a_gzip_bomb_at_the_decoded_cap() -> None:
    import gzip

    from app.core.http import ResponseTooLargeError

    bomb = gzip.compress(b"\x00" * 1_000_000)
    assert len(bomb) < 2_000
    http = _capped_client(_streamed(bomb, encoding="gzip"))
    with pytest.raises(ResponseTooLargeError):
        asyncio.run(http.request_capped("GET", "http://example.test/", max_bytes=10_000))


def test_production_settings_refuse_placeholder_and_low_entropy_secrets() -> None:
    from app.core.config import Settings
    from pydantic import SecretStr, ValidationError

    for weak in (
        "replace-with-a-long-random-secret",
        "a" * 32,
        "dev-only-change-me-please-32-bytes-min",
        "change-me-now-change-me-now-12345",
    ):
        with pytest.raises(ValidationError):
            Settings(app_env="production", app_secret_key=SecretStr(weak))
    strong = Settings(
        app_env="production",
        app_secret_key=SecretStr("vN7q2Zr9Xk4Lm8Wp3Yt6Hs1Jd5Gc0Bf2"),
    )
    assert strong.is_production is True


def test_a_placeholder_secret_is_refused_outside_test_mode() -> None:
    """Retest M5: `cp .env.example .env` left APP_ENV=development, which skipped the guard.

    A *configured* placeholder is never a legitimate key, so it is refused in development
    too. The bundled source-code default stays usable for a bare ``Settings()`` (unit tests,
    a local process without a .env) and is refused as soon as production is selected.
    """
    from app.core.config import Settings
    from pydantic import SecretStr, ValidationError

    for env in ("development", "production"):
        with pytest.raises(ValidationError):
            Settings(app_env=env, app_secret_key=SecretStr("replace-with-a-long-random-secret"))
    # A short but non-placeholder development key stays usable: the local editing loop must
    # not need production-grade material.
    assert (
        Settings(app_env="development", app_secret_key=SecretStr("short-dev-key")).app_env
        == "development"
    )
    # Tests may still use the deterministic default.
    assert Settings(app_env="test").app_env == "test"


def test_the_session_cookie_is_secure_on_an_https_deployment() -> None:
    """Retest M5: an https instance must never emit a non-Secure session cookie."""
    from app.core.config import Settings
    from pydantic import SecretStr

    key = SecretStr("vN7q2Zr9Xk4Lm8Wp3Yt6Hs1Jd5Gc0Bf2")
    assert Settings(
        app_env="development", app_secret_key=key, public_base_url="https://facts.example.org"
    ).session_cookie_secure
    assert Settings(
        app_env="production", app_secret_key=key, public_base_url="https://facts.example.org"
    ).session_cookie_secure
    # The plain-http editing loop keeps working.
    assert not Settings(
        app_env="development", app_secret_key=key, public_base_url="http://127.0.0.1:8000"
    ).session_cookie_secure


def test_a_template_placeholder_is_refused_as_an_administrator_password() -> None:
    """Retest M5: `replace-with-a-long-password` passed the length and character rules."""
    from app.core.errors import AppError
    from app.core.security import validate_password

    with pytest.raises(AppError):
        validate_password("replace-with-a-long-password", "admin@example.org")
    with pytest.raises(AppError):
        validate_password("Changeme-Please-2026", "admin@example.org")
    validate_password("Correct-horse-battery-9", "admin@example.org")


def test_the_batch_estimate_accepts_the_files_it_prices() -> None:
    """Retest regression: the estimate fell under the 2 MB default and could price no batch.

    A trailing-slash spelling must not downgrade the cap either, because Caddy would route
    the redirect target to the small default after the fact.
    """
    assert limit_for_path("/v1/documents/batches/estimate", "POST") == DOCUMENT_BATCH_LIMIT
    assert limit_for_path("/v1/documents/batches/estimate/", "POST") == DOCUMENT_BATCH_LIMIT
    assert limit_for_path("/v1/documents/batches/", "POST") == DOCUMENT_BATCH_LIMIT
    assert limit_for_path("/v1/documents/", "POST") == DOCUMENT_UPLOAD_LIMIT
    assert limit_for_path("/v1/factcheck/", "POST") == CHECK_LIMIT
    # Anything else under those prefixes stays small.
    assert limit_for_path("/v1/documents/batches/bch_1", "POST") == DEFAULT_LIMIT
    assert limit_for_path("/v1/documents/batches/estimate", "GET") == DEFAULT_LIMIT


def test_chunk_integrity_rejects_short_and_stale_chunks() -> None:
    """Retest H2: /v1/search and /v1/retrieval must use the same strict rule as checks."""
    from types import SimpleNamespace

    from app.services.chunk_integrity import chunk_matches_version

    document = SimpleNamespace(
        deleted=False,
        state="approved",
        version=2,
        content_hash="sha256:content",
    )
    version = SimpleNamespace(
        version=2, content_hash="sha256:content", content_md="The full approved passage."
    )
    assert chunk_matches_version("The full approved passage.", document, version)
    # A single word or a short fragment is not evidence.
    assert not chunk_matches_version("passage", document, version)
    # An old version of the same document is not current evidence.
    stale = SimpleNamespace(
        version=1, content_hash="sha256:content", content_md="The full approved passage."
    )
    assert not chunk_matches_version("The full approved passage.", document, stale)
    # A withdrawn or deleted document is never evidence.
    assert not chunk_matches_version(
        "The full approved passage.",
        SimpleNamespace(**{**vars(document), "deleted": True}),
        version,
    )


def test_the_llm_client_maps_an_open_circuit_to_a_503() -> None:
    """Retest regression: CircuitOpenError must not escape as an unhandled 500."""
    import httpx
    from app.core import http as http_module
    from app.core.config import Settings
    from app.llm.client import LLMClient, LLMError

    http_module._shared_breaker.cache_clear()

    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("provider down", request=request)

    client = LLMClient(Settings(), transport=httpx.MockTransport(failing_handler))
    mapped = False
    for _ in range(8):
        try:
            asyncio.run(client._request("GET", "http://gateway.test/v1/models"))
        except LLMError as exc:
            assert exc.status == 503
            mapped = True
            break
        except httpx.ConnectError:
            continue
    assert mapped, "the open circuit never became a client-visible 503"


def test_output_models_drop_a_non_http_url_instead_of_serializing_it() -> None:
    """A legacy stored URL must never reach a client as an href (finding M13)."""
    from app.contracts.api import (
        InputInfo,
        KeyEvidence,
        Provenance,
        ResearchDocumentSummary,
        SourceQualityBasis,
    )

    assert KeyEvidence(citation="E1", publisher="BKA", url="javascript:alert(1)").url is None
    assert (
        KeyEvidence(citation="E1", publisher="BKA", url="https://example.org/a").url
        == "https://example.org/a"
    )
    provenance = Provenance(
        document_id="doc_test",
        document_version=1,
        title="Fixture",
        publisher="BKA",
        url="file:///etc/passwd",
        source_quality="A",
        source_quality_basis=SourceQualityBasis(source="shipped_list", entry="bka"),
        language="en",
        origin_instance_id="inst_test",
        origin_document_id="doc_test",
    )
    assert provenance.url is None
    assert InputInfo(type="url", text="x", url="data:text/html,<script>").url is None
    summary = ResearchDocumentSummary(
        id="doc_test",
        title="Fixture",
        publisher="BKA",
        source_quality="A",
        language="en",
        url="//protocol-relative.example/a",
    )
    assert summary.url is None


def test_a_wildcard_cors_origin_is_refused() -> None:
    from app.core.config import Settings
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(cors_extension_origins=["*"])
    assert Settings(cors_extension_origins=["chrome-extension://abc"]).cors_extension_origins == [
        "chrome-extension://abc"
    ]


def test_reauthentication_never_moves_the_replay_counter_backwards() -> None:
    """Retest low: verify_reauth must not make an older TOTP window usable again."""
    import time
    from types import SimpleNamespace

    import pyotp
    from app.core.config import Settings
    from app.services.auth import encrypt_totp_secret, verify_totp
    from pydantic import SecretStr

    settings = Settings(app_secret_key=SecretStr("vN7q2Zr9Xk4Lm8Wp3Yt6Hs1Jd5Gc0Bf2"))
    secret = pyotp.random_base32()
    user = SimpleNamespace(
        totp_enabled=True,
        totp_secret_enc=encrypt_totp_secret(settings, secret),
        totp_recovery_codes=[],
        totp_last_counter=None,
    )
    now = int(time.time() // 30)
    current = pyotp.TOTP(secret).at(now * 30)
    previous = pyotp.TOTP(secret).at((now - 1) * 30)
    assert verify_totp(user, current, settings, single_use=False)[0] is True
    assert user.totp_last_counter == now
    # A re-authentication with an older code still succeeds (it is a valid code), but the
    # counter must stay at the newest accepted step.
    assert verify_totp(user, previous, settings, single_use=False)[0] is True
    assert user.totp_last_counter == now
    # A login (single-use) with that older code remains rejected.
    assert verify_totp(user, previous, settings, single_use=True)[0] is False
