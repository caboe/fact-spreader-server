# SPDX-License-Identifier: AGPL-3.0-or-later
"""Embedding model checks in the setup wizard (D139).

The wizard offered chat models as embedding candidates and accepted any id without a test.
These tests pin the three rules that replaced it: suggestions come only from the embedding
listing, a model is verified by a real embedding call with the corpus dimension, and the
verdict is a pure function over plain data.
"""

from __future__ import annotations

import json

import httpx
import pytest
from app.core.config import Settings
from app.core.errors import AppError
from app.core.ids import utcnow
from app.db.models import Provider
from app.services.capability_probes import probe_embedding_model
from app.services.providers import probe_embedding_models, probe_provider
from app.services.setup import embedding_test_verdict


def _provider(base_url: str = "https://emb.example.test/v1") -> Provider:
    return Provider(
        id="prv_test",
        name="embeddings",
        kind="openai_compatible",
        base_url=base_url,
        api_key_enc=None,
        is_local=False,
        enabled=True,
        created_at=utcnow(),
    )


def _settings() -> Settings:
    return Settings(app_env="test", embedding_dim=1024)


def test_verdict_passes_only_for_a_tested_vector_of_the_corpus_dimension() -> None:
    """Prevents regression: a model with another dimension must not be assigned (D139)."""
    assert embedding_test_verdict("tested", "dimension:1024", 1024, 1024) == (
        True,
        "dimension:1024",
    )
    passed, detail = embedding_test_verdict("tested", "dimension:768", 768, 1024)
    assert passed is False
    assert detail == "dimension_mismatch:768:expected:1024"


def test_verdict_keeps_the_provider_reason_when_the_probe_failed() -> None:
    """A provider error is a failed test with its reason, not a silent pass."""
    passed, detail = embedding_test_verdict(
        "failed", "provider_error:404:model not found", None, 1024
    )
    assert passed is False
    assert detail == "provider_error:404:model not found"


@pytest.mark.asyncio
async def test_embedding_suggestions_come_from_the_embedding_listing_only() -> None:
    """Prevents regression: the embedding dropdown listed chat models from /models (D139)."""
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        return httpx.Response(
            200, json={"data": [{"id": "baai/bge-m3"}, {"id": "cohere/embed-v3"}]}
        )

    ids = await probe_embedding_models(
        "https://openrouter.example.test/api/v1",
        "key",
        transport=httpx.MockTransport(handler),
    )
    assert ids == ["baai/bge-m3", "cohere/embed-v3"]
    assert requested == ["/api/v1/embeddings/models"]


@pytest.mark.asyncio
async def test_endpoint_without_an_embedding_listing_offers_no_suggestions() -> None:
    """No fallback to /models: a chat model must never appear as an embedding candidate."""
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        return httpx.Response(404, json={"error": "not found"})

    ids = await probe_embedding_models(
        "https://plain.example.test/v1", None, transport=httpx.MockTransport(handler)
    )
    assert ids == []
    assert requested == ["/v1/embeddings/models"]


@pytest.mark.asyncio
async def test_rejected_key_yields_no_suggestions_but_the_chat_probe_still_fails() -> None:
    """The credential check stays on /models; the listing only adds suggestions."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key"})

    transport = httpx.MockTransport(handler)
    assert (
        await probe_embedding_models("https://x.example.test/v1", "bad", transport=transport) == []
    )
    with pytest.raises(AppError) as raised:
        await probe_provider("https://x.example.test/v1", "bad", transport=transport)
    assert raised.value.code == "provider_auth_failed"


def _embedding_response(vectors: list[list[float]]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "data": [{"index": index, "embedding": vector} for index, vector in enumerate(vectors)],
            "usage": {"prompt_tokens": 12, "total_tokens": 12},
        },
    )


@pytest.mark.asyncio
async def test_embedding_probe_reports_the_returned_dimension() -> None:
    """The probe reports the length the provider really returns, not the configured one."""
    vector = [0.5] * 768

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"] == "bge-m3"
        return _embedding_response([vector, vector])

    result = await probe_embedding_model(
        _provider(), "bge-m3", _settings(), transport=httpx.MockTransport(handler)
    )
    assert result.status == "tested"
    assert result.dimension == 768
    assert embedding_test_verdict(result.status, result.detail, result.dimension, 1024)[0] is False


@pytest.mark.asyncio
async def test_cross_lingual_check_applies_only_to_multilingual_corpora() -> None:
    """A monolingual setting must not fail on a similarity it never promised."""
    left = [1.0] * 1024
    right = [-1.0] * 1024

    def handler(request: httpx.Request) -> httpx.Response:
        return _embedding_response([left, right])

    transport = httpx.MockTransport(handler)
    strict = await probe_embedding_model(
        _provider(), "m", _settings(), multilingual=True, transport=transport
    )
    relaxed = await probe_embedding_model(
        _provider(), "m", _settings(), multilingual=False, transport=transport
    )
    assert strict.status == "failed"
    assert strict.detail.startswith("cross_lingual_similarity_too_low")
    assert relaxed.status == "tested"
    assert relaxed.dimension == 1024


@pytest.mark.asyncio
async def test_malformed_embedding_response_is_a_failed_test() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"embedding": "not-a-vector"}]})

    result = await probe_embedding_model(
        _provider(), "m", _settings(), transport=httpx.MockTransport(handler)
    )
    assert result.status == "failed"
    assert result.detail == "malformed_embedding"
