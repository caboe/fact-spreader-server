"""Peer instance-document validation before a key row is written (PROTOCOL §17.2)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from app.core.config import Settings
from app.core.errors import AppError
from app.core.ids import new_id
from app.services.federation.identity import generate_key_pair
from app.services.federation.peers import (
    ensure_foreign_instance_id,
    merge_retirement,
    normalize_base_url,
    parse_instance_document,
    validate_instance_id,
)
from pydantic import SecretStr

# A fixed, valid ``inst_<ULID>`` identity; ids in the wild are generated with
# ``new_id("inst")`` (see the acceptance test below).
INSTANCE_ID = "inst_01J8ZQ9K3M4N5P6Q7R8S9T0V1W"


def _settings() -> Settings:
    return Settings(
        app_env="test",
        app_secret_key=SecretStr("test-app-secret-" + "x" * 32),
        federation_allow_insecure_http=True,
    )


def _payload(*kids: str, instance_id: str = INSTANCE_ID) -> dict[str, object]:
    return {
        "instance_id": instance_id,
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
    assert document.instance_id == INSTANCE_ID
    assert document.newest_active_key.kid == "key_1"
    assert document.newest_active_key.fingerprint


def test_the_parser_accepts_the_format_the_id_generator_produces() -> None:
    # Proves the pattern tracks ``new_id("inst")`` rather than a hand-written sample.
    generated = new_id("inst")
    assert validate_instance_id(generated) == generated
    assert parse_instance_document(_payload("key_1", instance_id=generated)).instance_id == (
        generated
    )


@pytest.mark.parametrize(
    "instance_id",
    [
        "",
        "inst_",
        "inst_peer",  # not a 26-character ULID
        "inst_01J8ZQ9K3M4N5P6Q7R8S9T0V1",  # too short
        "inst_01J8ZQ9K3M4N5P6Q7R8S9T0V1WX",  # too long
        "inst_01J8ZQ9K3M4N5P6Q7R8S9T0V1I",  # I is not in the Crockford alphabet
        "inst_01J8ZQ9K3M4N5P6Q7R8S9T0V1w",  # lowercase is never generated
        "doc_01J8ZQ9K3M4N5P6Q7R8S9T0V1W",  # wrong prefix
        "inst_01J8ZQ9K3M4N5P6Q7R8S9T0V1\n",  # control character at the right length
        "inst_" + "0" * 200,  # oversized
    ],
)
def test_a_malformed_instance_id_is_rejected(instance_id: str) -> None:
    with pytest.raises(AppError) as malformed:
        validate_instance_id(instance_id)
    assert malformed.value.status == 422
    assert malformed.value.code == "invalid_instance_id"

    with pytest.raises(AppError) as document:
        parse_instance_document(_payload("key_1", instance_id=instance_id))
    assert document.value.code == "invalid_instance_id"


def test_a_missing_or_non_string_instance_id_is_rejected() -> None:
    payload = _payload("key_1")
    del payload["instance_id"]
    with pytest.raises(AppError) as missing:
        parse_instance_document(payload)
    assert missing.value.code == "invalid_instance_id"

    numeric = _payload("key_1")
    numeric["instance_id"] = 42  # type: ignore[assignment]
    with pytest.raises(AppError) as wrong_type:
        parse_instance_document(numeric)
    assert wrong_type.value.code == "invalid_instance_id"


def test_a_peer_may_not_claim_this_instances_own_id() -> None:
    with pytest.raises(AppError) as own:
        ensure_foreign_instance_id(INSTANCE_ID, INSTANCE_ID)
    assert own.value.status == 409
    assert own.value.code == "peer_identity_conflict"


def test_a_foreign_or_uninitialised_instance_id_is_accepted() -> None:
    assert ensure_foreign_instance_id(INSTANCE_ID, "inst_01J8ZQ9K3M4N5P6Q7R8S9T0V1Z") is None
    # Before setup there is no own identity to conflict with; the format check still runs.
    assert ensure_foreign_instance_id(INSTANCE_ID, None) is None


def test_an_ipv6_base_url_keeps_its_brackets() -> None:
    assert (
        normalize_base_url("https://[2606:4700:4700::1111]:8443", _settings())
        == "https://[2606:4700:4700::1111]:8443"
    )


def test_a_recorded_key_retirement_is_never_cleared_or_moved_backwards() -> None:
    """FED-5: a peer could publish a retired key as active again and revive it."""
    retired = datetime(2026, 6, 1, tzinfo=UTC)
    later = datetime(2026, 7, 1, tzinfo=UTC)
    # Not yet retired: the first published retirement is recorded.
    assert merge_retirement(None, retired) == retired
    # Already retired: a re-published active marker cannot revive the key.
    assert merge_retirement(retired, None) == retired
    # Already retired: neither a later nor an earlier marker changes the first record.
    assert merge_retirement(retired, later) == retired
    assert merge_retirement(retired, datetime(2026, 5, 1, tzinfo=UTC)) == retired
    # Never retired stays never retired.
    assert merge_retirement(None, None) is None
