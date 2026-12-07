"""In-process fixed-window rate limiting for the unauthenticated auth surface.

Login, TOTP and first-run setup endpoints are the only places where a caller can spend
work without a credential, so they get a small dedicated limiter (audit finding M2). The
state lives on the application instance, not in a module global: a test or a restart starts
clean, and a second process would need a shared store (Redis) instead.

A per-IP and a per-principal-identifier counter are both checked. The exact route limits
are small because the endpoints are not hot paths; the response is a problem+json 429 with
a ``Retry-After`` header.
"""

from __future__ import annotations

import asyncio
import math
import time
from dataclasses import dataclass, field

from app.core.errors import AppError

# Login: a little more room than a human needs, far less than a brute-force run.
LOGIN_PER_EMAIL_MINUTE = 8
LOGIN_PER_IP_MINUTE = 30
# TOTP and setup are rarer and more sensitive.
TOTP_PER_USER_MINUTE = 6
SETUP_PER_IP_MINUTE = 10
WINDOW_SECONDS = 60.0


@dataclass
class _Window:
    started_at: float
    count: int


@dataclass
class RateLimiter:
    """Fixed-window counters keyed by bucket name.

    The bucket key includes the route family (``login:email``, ``login:ip``, …) and the
    caller identity, so one caller cannot spend another caller's budget.
    """

    windows: dict[str, _Window] = field(default_factory=dict)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    async def hit(self, key: str, *, limit: int, window_seconds: float = WINDOW_SECONDS) -> None:
        """Count one attempt and raise ``429 rate_limited`` when the window is full."""
        now = time.monotonic()
        async with self._lock:
            # Drop expired windows opportunistically so the dict cannot grow without bound.
            if len(self.windows) > 4096:
                self.windows = {
                    name: item
                    for name, item in self.windows.items()
                    if now - item.started_at < window_seconds
                }
            current = self.windows.get(key)
            if current is None or now - current.started_at >= window_seconds:
                self.windows[key] = _Window(started_at=now, count=1)
                return
            current.count += 1
            if current.count > limit:
                retry_after = max(1, math.ceil(window_seconds - (now - current.started_at)))
                raise AppError(
                    429,
                    "rate_limited",
                    "Too many attempts. Try again later.",
                    headers={"Retry-After": str(retry_after)},
                )

    async def reset(self, key: str) -> None:
        async with self._lock:
            self.windows.pop(key, None)
