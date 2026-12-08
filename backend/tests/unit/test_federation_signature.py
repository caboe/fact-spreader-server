"""Signed peer requests, replay protection and cursor binding (PROTOCOL §17.3-§17.4)."""

from __future__ import annotations

import time

import pytest
from app.core.config import Settings
from app.core.errors import AppError
from app.services.federation.cursor import cursor_position, decode_cursor, encode_cursor
from app.services.federation.identity import b64url_encode
from app.services.federation.nonces import (
    InMemoryNonceStore,
    NonceStoreUnavailable,
    RedisNonceStore,
)
from app.services.federation.signature import (
    parse_signature_headers,
    sign_headers,
    verify_request_signature,
)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import SecretStr
from starlette.requests import Request

INSTANCE = "inst_test"
KID = f"{INSTANCE}/key_test"
URL = "https://a.test/v1/federation/changes?limit=10"
AUTHORITY = "a.test"


def _public(private: Ed25519PrivateKey) -> str:
    return b64url_encode(private.public_key().public_bytes_raw())


def _request(url: str = URL, headers: dict[str, str] | None = None) -> Request:
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    raw_headers = [(b"host", parsed.netloc.encode())]
    for name, value in (headers or {}).items():
        raw_headers.append((name.lower().encode(), value.encode()))
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": parsed.scheme,
        "path": parsed.path,
        "raw_path": parsed.path.encode(),
        "query_string": parsed.query.encode(),
        "headers": raw_headers,
        "server": (parsed.hostname, parsed.port or 443),
        "client": ("127.0.0.1", 1234),
    }
    return Request(scope)


def _headers(private: Ed25519PrivateKey, **kwargs: object) -> dict[str, str]:
    return sign_headers("GET", URL, private_key=private, keyid=KID, **kwargs)  # type: ignore[arg-type]


def _settings() -> Settings:
    return Settings(
        app_env="test",
        app_secret_key=SecretStr("test-app-secret-" + "x" * 32),
    )


def _error_code(exc_info: pytest.ExceptionInfo[AppError]) -> str:
    return exc_info.value.code


def test_a_correctly_signed_get_verifies() -> None:
    private = Ed25519PrivateKey.generate()
    request = _request(headers=_headers(private))
    parsed = verify_request_signature(
        request, public_key_b64=_public(private), expected_authority=AUTHORITY
    )
    assert parsed.instance_id == INSTANCE
    assert parsed.kid == "key_test"


def test_a_signature_over_another_authority_is_rejected() -> None:
    private = Ed25519PrivateKey.generate()
    request = _request(headers=_headers(private))
    with pytest.raises(AppError) as exc:
        verify_request_signature(
            request, public_key_b64=_public(private), expected_authority="b.test"
        )
    assert _error_code(exc) == "signature_invalid"


def test_a_tampered_query_or_path_invalidates_the_signature() -> None:
    private = Ed25519PrivateKey.generate()
    headers = _headers(private)
    with pytest.raises(AppError) as changed_query:
        verify_request_signature(
            _request(URL.replace("limit=10", "limit=200"), headers),
            public_key_b64=_public(private),
            expected_authority=AUTHORITY,
        )
    assert changed_query.value.code == "signature_invalid"
    with pytest.raises(AppError) as changed_path:
        verify_request_signature(
            _request("https://a.test/v1/federation/manifest", headers),
            public_key_b64=_public(private),
            expected_authority=AUTHORITY,
        )
    assert changed_path.value.code == "signature_invalid"


def test_a_wrong_key_does_not_verify() -> None:
    private = Ed25519PrivateKey.generate()
    other = Ed25519PrivateKey.generate()
    request = _request(headers=_headers(private))
    with pytest.raises(AppError) as exc:
        verify_request_signature(
            request, public_key_b64=_public(other), expected_authority=AUTHORITY
        )
    assert exc.value.code == "signature_invalid"


def test_a_creation_time_outside_five_minutes_is_expired() -> None:
    private = Ed25519PrivateKey.generate()
    old = int(time.time()) - 301
    request = _request(headers=_headers(private, created=old))
    with pytest.raises(AppError) as exc:
        parse_signature_headers(request)
    assert exc.value.code == "signature_expired"


def test_a_signature_must_cover_exactly_the_expected_components() -> None:
    private = Ed25519PrivateKey.generate()
    headers = _headers(private)
    signature_input = headers["Signature-Input"]
    three = signature_input.replace('"@query"', '"content-digest"').replace(
        '"@path" "content-digest"', '"@path"'
    )
    with pytest.raises(AppError) as missing:
        parse_signature_headers(_request(headers={**headers, "Signature-Input": three}))
    assert missing.value.code == "signature_invalid"
    extra = signature_input.replace(
        '("@method" "@authority" "@path" "@query")',
        '("@method" "@authority" "@path" "@query" "content-digest")',
    )
    with pytest.raises(AppError) as too_many:
        parse_signature_headers(_request(headers={**headers, "Signature-Input": extra}))
    assert too_many.value.code == "signature_invalid"


def test_unsigned_requests_and_wrong_algorithms_are_rejected() -> None:
    with pytest.raises(AppError) as unsigned:
        parse_signature_headers(_request())
    assert unsigned.value.code == "signature_invalid"
    private = Ed25519PrivateKey.generate()
    headers = _headers(private)
    headers["Signature-Input"] = headers["Signature-Input"].replace(
        'alg="ed25519"', 'alg="rsa-pss-sha512"'
    )
    with pytest.raises(AppError) as wrong_alg:
        parse_signature_headers(_request(headers=headers))
    assert wrong_alg.value.code == "signature_invalid"


@pytest.mark.asyncio
async def test_a_nonce_is_accepted_once_and_then_replayed() -> None:
    store = InMemoryNonceStore()
    assert await store.remember("inst:nonce", 600) is True
    assert await store.remember("inst:nonce", 600) is False
    assert await store.remember("inst:other", 600) is True


@pytest.mark.asyncio
async def test_a_broken_replay_store_fails_closed() -> None:
    class BrokenRedis:
        async def set(self, *args: object, **kwargs: object) -> object:
            raise ConnectionError("redis is down")

    with pytest.raises(NonceStoreUnavailable):
        await RedisNonceStore(BrokenRedis()).remember("nonce", 600)


def test_a_cursor_is_bound_to_the_peer_and_cannot_be_forged() -> None:
    settings = _settings()
    cursor = encode_cursor(settings, instance_id=INSTANCE, seq=42)
    assert decode_cursor(settings, instance_id=INSTANCE, cursor=cursor) == 42
    with pytest.raises(AppError) as other_peer:
        decode_cursor(settings, instance_id="inst_other", cursor=cursor)
    assert other_peer.value.code == "invalid_cursor"
    payload, mac = cursor.split(".", 1)
    forged = payload[:-2] + ("AA" if payload[-2:] != "AA" else "BB") + "." + mac
    with pytest.raises(AppError) as tampered:
        decode_cursor(settings, instance_id=INSTANCE, cursor=forged)
    assert tampered.value.code == "invalid_cursor"
    assert cursor_position(settings, instance_id=INSTANCE, cursor="garbage") is None


def test_the_signed_path_is_the_encoded_request_target_not_the_decoded_path() -> None:
    """FED-11: verifying the decoded ``request.url.path`` let proxies change the signed value."""
    private = Ed25519PrivateKey.generate()
    encoded_url = "https://a.test/v1/federation/changes%41?limit=10"
    headers = sign_headers("GET", encoded_url, private_key=private, keyid=KID)
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "https",
        "path": "/v1/federation/changesA",  # what a decoding proxy hands the app
        "raw_path": b"/v1/federation/changes%41",
        "query_string": b"limit=10",
        "headers": [(b"host", b"a.test")],
        "server": ("a.test", 443),
        "client": ("127.0.0.1", 1234),
    }
    for name, value in headers.items():
        scope["headers"].append((name.lower().encode(), value.encode()))
    parsed = verify_request_signature(
        Request(scope), public_key_b64=_public(private), expected_authority=AUTHORITY
    )
    assert parsed.kid == "key_test"
