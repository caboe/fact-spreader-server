"""Per-peer request limiting for the export surface (PROTOCOL §17.8).

A fixed one-minute window keyed by the peer's instance id. Production uses Redis; an
unavailable limiter fails open, because it protects capacity rather than authentication.
The sync client treats 429 specially and honours ``Retry-After`` (see ``client.py``).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)``."""
        ...  # pragma: no cover - protocol


class RedisRateLimiter:
    def __init__(self, client: Any) -> None:
        self._client = client

    async def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        bucket = int(time.time() // window_seconds)
        cache_key = f"federation:rate:{key}:{bucket}"
        try:
            count = int(await self._client.incr(cache_key))
            if count == 1:
                await self._client.expire(cache_key, window_seconds + 5)
            if count <= limit:
                return True, 0
            ttl = int(await self._client.ttl(cache_key))
            return False, max(1, ttl or window_seconds)
        except Exception:
            logger.warning("federation_rate_limiter_unavailable")
            return True, 0


class InMemoryRateLimiter:
    """Deterministic limiter for the two-instance harness."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._counts: dict[str, tuple[int, int]] = {}

    async def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        bucket = int(self._clock() // window_seconds)
        stored_bucket, count = self._counts.get(key, (bucket, 0))
        if stored_bucket != bucket:
            count = 0
        count += 1
        self._counts[key] = (bucket, count)
        if count <= limit:
            return True, 0
        return False, max(1, window_seconds - int(self._clock() % window_seconds))
