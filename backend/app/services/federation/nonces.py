"""Replay protection for signed federation requests (PROTOCOL §17.3).

A nonce is remembered for 600 s. Production uses Redis with ``SET NX EX``; if Redis is
unavailable the endpoint fails closed with ``503`` — there is no unsigned or replay-tolerant
bypass. The in-memory store exists for the two-instance test harness and for unit tests.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Protocol

NONCE_KEY_PREFIX = "federation:nonce:"


class NonceStoreUnavailable(RuntimeError):
    """The replay store could not answer; the caller must fail closed."""


class NonceStore(Protocol):
    async def remember(self, key: str, ttl_seconds: int) -> bool:
        """Return True for a fresh nonce and False for a replay."""
        ...  # pragma: no cover - protocol


class RedisNonceStore:
    def __init__(self, client: Any) -> None:
        self._client = client

    async def remember(self, key: str, ttl_seconds: int) -> bool:
        try:
            stored = await self._client.set(NONCE_KEY_PREFIX + key, "1", ex=ttl_seconds, nx=True)
        except Exception as exc:  # redis errors are transport errors
            raise NonceStoreUnavailable("The replay store is unavailable.") from exc
        return bool(stored)


class InMemoryNonceStore:
    """Deterministic store for tests; not used in production."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._seen: dict[str, float] = {}

    async def remember(self, key: str, ttl_seconds: int) -> bool:
        now = self._clock()
        expired = [item for item, expiry in self._seen.items() if expiry <= now]
        for item in expired:
            del self._seen[item]
        if key in self._seen:
            return False
        self._seen[key] = now + ttl_seconds
        return True
