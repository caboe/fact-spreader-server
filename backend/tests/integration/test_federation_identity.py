"""Instance identity: one encrypted Ed25519 key pair, published for peers (PROTOCOL §17.2)."""

from __future__ import annotations

from typing import Any

import pytest
from app.core.config import Settings
from app.db.models import InstanceSigningKey
from app.services.federation.identity import (
    b64url_encode,
    decrypt_private_key,
    fingerprint,
)
from sqlalchemy import select

pytestmark = [pytest.mark.integration, pytest.mark.federation]


async def test_first_start_creates_exactly_one_key_and_publishes_it(
    app: Any, client: Any, settings: Settings
) -> None:
    first = await client.get("/v1/instance")
    assert first.status_code == 200, first.text
    federation = first.json()["federation"]
    assert federation["protocol_version"] == "fcp-fed/1"
    assert len(federation["keys"]) == 1
    published = federation["keys"][0]
    assert published["alg"] == "Ed25519"
    assert published["kid"]
    assert published["created_at"]
    assert published["retired_at"] is None
    assert published["public_key"]

    # A second read must not mint a second identity.
    second = await client.get("/v1/instance")
    assert len(second.json()["federation"]["keys"]) == 1

    async with app.state.db.session_factory() as session:
        rows = (await session.execute(select(InstanceSigningKey))).scalars().all()
        assert len(rows) == 1
        row = rows[0]
        assert row.kid == published["kid"]
        assert row.public_key == published["public_key"]
        # The private seed is encrypted at rest and only the deployment secret opens it.
        assert row.private_key_encrypted != row.public_key.encode()
        private = decrypt_private_key(settings, row)
        derived = b64url_encode(private.public_key().public_bytes_raw())
        assert derived == row.public_key
        assert fingerprint(row.public_key)


async def test_key_rotation_publishes_a_new_key_and_keeps_the_old_one_for_a_day(
    app: Any, client: Any
) -> None:
    first = await client.get("/v1/instance")
    first_key = first.json()["federation"]["keys"][0]

    rotated = await client.post("/api/federation/keys/rotate", json={})
    assert rotated.status_code == 200, rotated.text
    body = rotated.json()
    assert body["new_key"]["kid"] != first_key["kid"]
    assert body["previous_retired_at"]

    published = (await client.get("/v1/instance")).json()["federation"]["keys"]
    assert len(published) == 2
    active = [key for key in published if key["retired_at"] is None]
    assert len(active) == 1
    assert active[0]["kid"] == body["new_key"]["kid"]
    old = next(key for key in published if key["kid"] == first_key["kid"])
    assert old["retired_at"] is not None

    keys = await client.get("/api/federation/keys")
    assert keys.status_code == 200
    assert len(keys.json()) == 2

    second = await client.post("/api/federation/keys/rotate", json={})
    assert second.status_code == 200
    published = (await client.get("/v1/instance")).json()["federation"]["keys"]
    assert len(published) == 3
    assert len([key for key in published if key["retired_at"] is None]) == 1
