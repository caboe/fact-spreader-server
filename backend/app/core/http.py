"""Outbound HTTP with a timeout, a retry budget and a circuit breaker.

Hard invariant 14 applies to every outbound call. Breaker state is shared per origin across
``OutboundHTTP`` instances through a bounded module-level registry, so a caller that builds a
fresh instance per request (``fetch_readable`` does) still observes earlier failures and the
circuit can open. The breaker is in-process for Phase 1; a shared breaker can move to Redis
when the backend is replicated.
"""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import httpx


class CircuitOpenError(RuntimeError):
    pass


class ResponseTooLargeError(RuntimeError):
    """The streamed response exceeded the caller's byte cap (finding H5)."""


@dataclass
class CircuitBreaker:
    failure_threshold: int = 5
    cooldown_seconds: float = 30.0
    failures: int = 0
    opened_at: float | None = None
    # State changes below are synchronous, so a thread lock is enough and keeps a shared
    # breaker usable from any event loop (an asyncio.Lock would bind to the first one).
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    async def allow(self) -> None:
        with self._lock:
            if self.opened_at is None:
                return
            if time.monotonic() - self.opened_at >= self.cooldown_seconds:
                self.opened_at = None
                self.failures = 0
                return
            raise CircuitOpenError("circuit breaker is open")

    async def record_success(self) -> None:
        with self._lock:
            self.failures = 0
            self.opened_at = None

    async def record_failure(self) -> None:
        with self._lock:
            self.failures += 1
            if self.failures >= self.failure_threshold:
                self.opened_at = time.monotonic()


@lru_cache(maxsize=1024)
def _shared_breaker(origin: str) -> CircuitBreaker:
    """Return the process-wide breaker for an origin; the LRU bound caps registry memory."""
    return CircuitBreaker()


class OutboundHTTP:
    """Small wrapper used by the LightRAG client and the LLM client.

    Retries are deliberately bounded: a failed pipeline call gets at most one retry after
    a short backoff. Non-idempotent calls (POST) are only retried on connection errors and
    5xx responses, and the gateway/lightrag endpoints are idempotent enough for that.
    """

    def __init__(
        self,
        *,
        timeout: float = 30.0,
        retries: int = 1,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._timeout = timeout
        self._retries = retries
        self._transport = transport

    def breaker_for(self, base_url: str) -> CircuitBreaker:
        """Return the shared breaker for an origin.

        The registry is keyed by origin rather than by instance so a short-lived
        ``OutboundHTTP`` still shares state with earlier instances for the same origin.
        """
        return _shared_breaker(base_url.rstrip("/"))

    async def request(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,
        headers: dict[str, str] | None = None,
        request_timeout: float | None = None,
        extensions: dict[str, Any] | None = None,
    ) -> httpx.Response:
        origin = str(httpx.URL(url).copy_with(path="", query=b""))
        breaker = self.breaker_for(origin)
        await breaker.allow()
        attempt = 0
        last_error: Exception | None = None
        while attempt <= self._retries:
            try:
                async with httpx.AsyncClient(
                    timeout=request_timeout or self._timeout,
                    transport=self._transport,
                    follow_redirects=False,
                    # Proxy environment variables must not redirect a checked connection.
                    trust_env=False,
                ) as client:
                    response = await client.request(
                        method, url, json=json, headers=headers, extensions=extensions
                    )
                if response.status_code >= 500 and attempt < self._retries:
                    await breaker.record_failure()
                    attempt += 1
                    await asyncio.sleep(0.2 * attempt)
                    continue
                if response.status_code >= 500:
                    await breaker.record_failure()
                else:
                    await breaker.record_success()
                return response
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
                last_error = exc
                await breaker.record_failure()
                attempt += 1
                if attempt > self._retries:
                    break
                await asyncio.sleep(0.2 * attempt)
        assert last_error is not None  # loop only exits after an exception
        raise last_error

    async def request_capped(
        self,
        method: str,
        url: str,
        *,
        max_bytes: int,
        headers: dict[str, str] | None = None,
        request_timeout: float | None = None,
        extensions: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        """Fetch a response, counting decoded bytes and aborting above ``max_bytes``.

        ``httpx`` decompresses content streams before yielding them, so a gzip bomb is cut
        off at the cap instead of being materialised at its expanded size. The whole read
        is also bounded by one overall deadline, so a slow-drip server cannot hold a
        request open indefinitely (findings H5).
        """
        origin = str(httpx.URL(url).copy_with(path="", query=b""))
        breaker = self.breaker_for(origin)
        await breaker.allow()
        timeout = request_timeout or self._timeout
        attempt = 0
        last_error: Exception | None = None
        while attempt <= self._retries:
            try:
                async with asyncio.timeout(timeout):
                    async with (
                        httpx.AsyncClient(
                            timeout=timeout,
                            transport=self._transport,
                            follow_redirects=False,
                            trust_env=False,
                        ) as client,
                        client.stream(
                            method, url, headers=headers, extensions=extensions
                        ) as response,
                    ):
                        status = response.status_code
                        response_headers = {key: value for key, value in response.headers.items()}
                        if status in {301, 302, 303, 307, 308}:
                            # The caller only needs the Location; do not read a body that
                            # may itself be a bomb.
                            body = b""
                        else:
                            chunks: list[bytes] = []
                            total = 0
                            async for chunk in response.aiter_bytes():
                                total += len(chunk)
                                if total > max_bytes:
                                    raise ResponseTooLargeError(
                                        "The response is larger than the configured cap."
                                    )
                                chunks.append(chunk)
                            body = b"".join(chunks)
                if status >= 500 and attempt < self._retries:
                    await breaker.record_failure()
                    attempt += 1
                    await asyncio.sleep(0.2 * attempt)
                    continue
                if status >= 500:
                    await breaker.record_failure()
                else:
                    await breaker.record_success()
                return status, response_headers, body
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
                last_error = exc
                await breaker.record_failure()
                attempt += 1
                if attempt > self._retries:
                    break
                await asyncio.sleep(0.2 * attempt)
            except TimeoutError:
                # ``asyncio.timeout`` raises the builtin, not httpx's subclass. Surface it
                # as a transport error so callers keep one exception family.
                last_error = httpx.ReadTimeout("the overall response deadline expired")
                await breaker.record_failure()
                attempt += 1
                if attempt > self._retries:
                    break
                await asyncio.sleep(0.2 * attempt)
        assert last_error is not None
        raise last_error
