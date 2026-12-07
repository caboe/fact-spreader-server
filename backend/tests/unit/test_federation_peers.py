"""Peer instance-document validation before a key row is written (PROTOCOL §17.2)."""

from __future__ import annotations

import pytest
from app.core.config import Settings
from app.core.errors import AppError
from app.services.federation.identity import generate_key_pair
from app.services.federation.peers import normalize_base_url, parse_instance_document
from pydantic import SecretStr


def _settings() -> Settings:
    return Settings(
        app_env="test",
        app_secret_key=SecretStr("test-app-secret-" + "x" * 32),
        federation_allow_insecure_http=True,
    )


def _payload(*kids: str) -> dict[str, object]:
    return {
        "instance_id": "inst_peer",
        "name": "Peer",
        "federation": {
            "protocol_version": "fcp-fed/1",
            "keys": [
                {
                    "kid": kid,
                    "alg": "Ed25519",
                    "public_key": generate_key_pair()[1],
                    "created_at": "2026-01-01T00:00:00Z",
                    "retired_at": None,
                }
                for kid in kids
            ],
        },
    }


def test_duplicate_or_empty_key_ids_are_rejected() -> None:
    with pytest.raises(AppError) as duplicate:
        parse_instance_document(_payload("key_1", "key_1"))
    assert duplicate.value.code == "unsupported_version"
    with pytest.raises(AppError) as empty:
        parse_instance_document(_payload(""))
    assert empty.value.code == "unsupported_version"


def test_a_valid_document_is_parsed_with_a_fingerprint() -> None:
    document = parse_instance_document(_payload("key_1"))
    assert document.instance_id == "inst_peer"
    assert document.newest_active_key.kid == "key_1"
    assert document.newest_active_key.fingerprint


def test_an_ipv6_base_url_keeps_its_brackets() -> None:
    assert (
        normalize_base_url("https://[2606:4700:4700::1111]:8443", _settings())
        == "https://[2606:4700:4700::1111]:8443"
    )
