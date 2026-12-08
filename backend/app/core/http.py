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
import zlib
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import httpx


class CircuitOpenError(RuntimeError):
    pass


class ResponseTooLargeError(RuntimeError):
    """The streamed response exceeded the caller's byte cap (finding H5)."""


class UnsupportedContentEncoding(RuntimeError):
    """The response uses a content encoding the capped reader refuses to guess about."""


class InvalidCompressedResponse(RuntimeError):
    """The declared content encoding could not be decoded."""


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
        breaker_key: str | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        """Fetch a response, decoding it ourselves under a hard byte cap.

        The retest found that stacked ``Content-Encoding: gzip, gzip`` expanded 1.7 KiB to
        1.7 GiB before the cap, because httpx decoded the body before yielding chunks. The
        reader therefore asks for ``identity``, reads the *raw* bytes through a cap, and
        decodes exactly one gzip/deflate layer with ``zlib.decompressobj(max_length)``.
        Multiple or unknown encodings are refused rather than guessed about (finding H5b).

        The whole read is also bounded by one overall deadline, so a slow-drip server
        cannot hold a request open indefinitely.
        """
        # The fetched URL is pinned to an IP for SSRF safety; the breaker must be keyed
        # by the *public host* instead, otherwise five failures against one shared CDN
        # address would block every site behind it (retest regression).
        origin = breaker_key or str(httpx.URL(url).copy_with(path="", query=b""))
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
                            method,
                            url,
                            headers={"Accept-Encoding": "identity", **(headers or {})},
                            extensions=extensions,
                        ) as response,
                    ):
                        status = response.status_code
                        response_headers = {key: value for key, value in response.headers.items()}
                        if status in {301, 302, 303, 307, 308}:
                            # The caller only needs the Location; do not read a body that
                            # may itself be a bomb.
                            body = b""
                        else:
                            if response.is_stream_consumed:
                                # A preloaded transport response has already applied
                                # httpx's content decoding; use it as-is so a test double
                                # is not decoded twice.
                                try:
                                    body = bytes(response.content)
                                except httpx.HTTPError as exc:
                                    raise InvalidCompressedResponse(
                                        "The response could not be decompressed."
                                    ) from exc
                                if len(body) > max_bytes:
                                    raise ResponseTooLargeError(
                                        "The response is larger than the cap."
                                    )
                            else:
                                raw = bytearray()
                                async for chunk in response.aiter_raw():
                                    raw.extend(chunk)
                                    if len(raw) > max_bytes:
                                        raise ResponseTooLargeError(
                                            "The compressed response is larger than the cap."
                                        )
                                body = _decode_content(
                                    bytes(raw),
                                    response_headers.get("content-encoding", ""),
                                    max_bytes,
                                )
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


_WBITS_BY_ENCODING = {"gzip": zlib.MAX_WBITS | 16, "deflate": zlib.MAX_WBITS}


def _decode_content(raw: bytes, encoding: str, max_bytes: int) -> bytes:
    """Decode at most one gzip/deflate layer without ever materialising more than the cap."""
    layers = [part.strip().lower() for part in encoding.split(",") if part.strip()]
    if not layers or layers == ["identity"]:
        if len(raw) > max_bytes:
            raise ResponseTooLargeError("The response is larger than the configured cap.")
        return raw
    if len(layers) != 1 or layers[0] not in _WBITS_BY_ENCODING:
        raise UnsupportedContentEncoding(
            "Only a single gzip or deflate content encoding is accepted."
        )
    decompressor = zlib.decompressobj(_WBITS_BY_ENCODING[layers[0]])
    out = bytearray()
    data = raw
    try:
        while data:
            remaining = max_bytes + 1 - len(out)
            out.extend(decompressor.decompress(data, remaining))
            if len(out) > max_bytes:
                raise ResponseTooLargeError("The decoded response is larger than the cap.")
            data = decompressor.unconsumed_tail
        out.extend(decompressor.flush(max_bytes + 1 - len(out)))
    except zlib.error as exc:
        raise InvalidCompressedResponse("The response could not be decompressed.") from exc
    if len(out) > max_bytes:
        raise ResponseTooLargeError("The decoded response is larger than the cap.")
    return bytes(out)
