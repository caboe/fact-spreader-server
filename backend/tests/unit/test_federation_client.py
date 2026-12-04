"""Peer client retries: 5xx and 429 are retried, other 4xx are not (PROTOCOL §17.8)."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from app.core.config import Settings
from app.core.security import SecretBox
from app.db.models import FederationPeer, InstanceSigningKey
from app.services.federation.client import FederationClient, FederationClientError
from app.services.federation.identity import generate_key_pair
from pydantic import SecretStr


def _settings() -> Settings:
    return Settings(
        app_env="test",
        app_secret_key=SecretStr("test-app-secret-" + "x" * 32),
        federation_retry_attempts=3,
        federation_retry_base_seconds=0.0,
    )


def _client(transport: httpx.AsyncBaseTransport) -> FederationClient:
    settings = _settings()
    _kid, public_key, seed = generate_key_pair()
    key = InstanceSigningKey(
        kid="key_test",
        public_key=public_key,
        private_key_encrypted=SecretBox(settings.secret_material).encrypt(seed),
        created_at=datetime.now(UTC),
        retired_at=None,
    )
    return FederationClient(
        settings=settings,
        instance_id="inst_test",
        key_row=key,
        transport=transport,
    )


def _peer() -> FederationPeer:
    return FederationPeer(
        id="peer_1",
        base_url="http://peer.test",
        instance_id="inst_peer",
        name="Peer",
        trust_cap="B",
        approval_mode="review",
        pull=True,
        serve=False,
        status="active",
        consecutive_failures=0,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )


async def test_two_server_errors_are_retried_and_the_third_attempt_wins() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(503, json={"code": "peer_unavailable"})
        return httpx.Response(200, json={"ok": True})

    client = _client(httpx.MockTransport(handler))
    assert await client.manifest(_peer()) == {"ok": True}
    assert calls == 3


async def test_a_client_error_is_not_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404, json={"code": "not_found", "detail": "missing"})

    client = _client(httpx.MockTransport(handler))
    with pytest.raises(FederationClientError) as exc:
        await client.manifest(_peer())
    assert exc.value.code == "not_found"
    assert calls == 1


async def test_a_rate_limit_is_honoured_and_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, json={"code": "rate_limited"}, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"ok": True})

    client = _client(httpx.MockTransport(handler))
    assert await client.manifest(_peer()) == {"ok": True}
    assert calls == 2


async def test_a_connection_error_is_retried_and_then_reported() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("refused", request=request)

    client = _client(httpx.MockTransport(handler))
    with pytest.raises(FederationClientError) as exc:
        await client.manifest(_peer())
    assert exc.value.code == "peer_unavailable"
    assert exc.value.retryable is True
    assert calls == 3
