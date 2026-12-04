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
