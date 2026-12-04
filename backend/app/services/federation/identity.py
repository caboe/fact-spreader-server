"""The instance's Ed25519 identity (PROTOCOL §17.2, DECISIONS.md D105).

One active key pair per instance. The private seed is encrypted with the provider-key key
(``SecretBox``), so a database dump without ``APP_SECRET_KEY`` cannot sign as this instance.
The public key is stored raw and published as base64url; its SHA-256 fingerprint is what an
operator compares out of band.
"""

from __future__ import annotations

import base64
import hashlib
from datetime import timedelta

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.ids import new_id, utcnow
from app.core.security import SecretBox
from app.db.models import InstanceSigningKey

# Serialises "create the first key" across two application processes starting at once.
IDENTITY_LOCK_KEY = 0x66656402


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def public_key_bytes(public_key_b64: str) -> bytes:
    raw = b64url_decode(public_key_b64)
    if len(raw) != 32:
        raise ValueError("an Ed25519 public key is 32 bytes")
    return raw


def fingerprint(public_key_b64: str) -> str:
    """Base64url SHA-256 of the raw public key bytes (PROTOCOL §17.2)."""
    return b64url_encode(hashlib.sha256(public_key_bytes(public_key_b64)).digest())


def generate_key_pair() -> tuple[str, str, str]:
    """Return ``(kid, public_key_b64, private_seed_b64)``."""
    private = Ed25519PrivateKey.generate()
    seed = private.private_bytes_raw()
    public = private.public_key().public_bytes_raw()
    return new_id("key"), b64url_encode(public), b64url_encode(seed)


def private_key_from_seed(seed_b64: str) -> Ed25519PrivateKey:
    seed = b64url_decode(seed_b64)
    if len(seed) != 32:
        raise ValueError("an Ed25519 private seed is 32 bytes")
    return Ed25519PrivateKey.from_private_bytes(seed)


def public_key_from_b64(public_key_b64: str) -> Ed25519PublicKey:
    return Ed25519PublicKey.from_public_bytes(public_key_bytes(public_key_b64))


def decrypt_private_key(settings: Settings, row: InstanceSigningKey) -> Ed25519PrivateKey:
    seed = SecretBox(settings.secret_material).decrypt(row.private_key_encrypted)
    return private_key_from_seed(seed)


async def active_instance_key(
    session: AsyncSession, *, lock: bool = False
) -> InstanceSigningKey | None:
    statement = (
        select(InstanceSigningKey)
        .where(InstanceSigningKey.retired_at.is_(None))
        .order_by(InstanceSigningKey.created_at.desc())
        .limit(1)
    )
    if lock:
        statement = statement.with_for_update()
    return (await session.execute(statement)).scalar_one_or_none()


ROTATION_OVERLAP = timedelta(hours=24)


async def rotate_instance_key(
    session: AsyncSession, settings: Settings
) -> tuple[InstanceSigningKey, InstanceSigningKey | None]:
    """Create a new key and leave the previous one published for 24 hours (PROTOCOL §17.2).

    The caller commits; the new key is the only active key immediately, the old one keeps a
    ``retired_at`` in the future so peers can verify it during the overlap.
    """
    await session.execute(select(func.pg_advisory_xact_lock(IDENTITY_LOCK_KEY)))
    previous = await active_instance_key(session)
    now = utcnow()
    if previous is not None:
        previous.retired_at = now + ROTATION_OVERLAP
    kid, public_key, seed = generate_key_pair()
    new_key = InstanceSigningKey(
        kid=kid,
        public_key=public_key,
        private_key_encrypted=SecretBox(settings.secret_material).encrypt(seed),
        created_at=now,
        retired_at=None,
    )
    session.add(new_key)
    await session.flush()
    return new_key, previous


async def ensure_instance_key(session: AsyncSession, settings: Settings) -> InstanceSigningKey:
    """Return the active key, creating the first one if the instance has none.

    Called at application start, by the setup wizard and by the bootstrap CLI, so an
    instance upgraded from v1 gets its pair on the first v2 start (PROTOCOL §17.2).
    """
    await session.execute(select(func.pg_advisory_xact_lock(IDENTITY_LOCK_KEY)))
    existing = await active_instance_key(session)
    if existing is not None:
        return existing
    kid, public_key, seed = generate_key_pair()
    row = InstanceSigningKey(
        kid=kid,
        public_key=public_key,
        private_key_encrypted=SecretBox(settings.secret_material).encrypt(seed),
        created_at=utcnow(),
        retired_at=None,
    )
    session.add(row)
    await session.flush()
    return row
