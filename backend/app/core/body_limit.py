"""ASGI request-body limit in front of the route handlers (audit finding H5).

Caddy caps the same paths at the edge, but the backend also runs behind the development
Vite proxy and is reachable on loopback, so the limit is enforced a second time here. The
check is cheap: a declared ``Content-Length`` over the cap is rejected before the route
reads anything, and a chunked body is counted as it arrives.

FastAPI parses a declared JSON body before authentication runs, so without this an
anonymous request could make the process materialise hundreds of megabytes. The large
caps are scoped to the exact POST routes that accept an upload: a document batch (200 MB,
PROTOCOL §2 limits table), a single document upload and a fact-check upload (the 20 MB
file cap plus multipart overhead). Every other path — including JSON PATCH/GET calls under
those prefixes — gets the small default, so a 220 MB anonymous body cannot reach a route
that never reads one (retest H5a).
"""

from __future__ import annotations

import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

MIB = 1024 * 1024

DEFAULT_LIMIT = 2 * MIB
API_LIMIT = 2 * MIB
INTERNAL_LIMIT = 2 * MIB
CHECK_LIMIT = 32 * MIB
DOCUMENT_UPLOAD_LIMIT = 32 * MIB
DOCUMENT_BATCH_LIMIT = 220 * MIB

# Exact request routes that may carry a large body. Everything else is small. The batch
# estimate sends the same files as the submission it prices, so it shares the batch cap;
# with only 2 MB it could not price any batch above 2 MB (retest regression).
_ROUTE_LIMITS: tuple[tuple[str, str, int], ...] = (
    ("POST", "/v1/documents/batches", DOCUMENT_BATCH_LIMIT),
    ("POST", "/v1/documents/batches/estimate", DOCUMENT_BATCH_LIMIT),
    ("POST", "/v1/documents", DOCUMENT_UPLOAD_LIMIT),
    ("POST", "/v1/factcheck", CHECK_LIMIT),
)
_DEFAULT_PATH_LIMITS: tuple[tuple[str, int], ...] = (
    ("/api/", API_LIMIT),
    ("/internal/", INTERNAL_LIMIT),
)


def limit_for_path(path: str, method: str = "") -> int:
    """Return the body cap for one (method, path) pair; unknown pairs get the default."""
    upper = method.upper()
    for rule_method, rule_path, limit in _ROUTE_LIMITS:
        if upper == rule_method and path.rstrip("/") == rule_path.rstrip("/"):
            return limit
    for prefix, limit in _DEFAULT_PATH_LIMITS:
        if path == prefix.rstrip("/") or path.startswith(prefix):
            return limit
    return DEFAULT_LIMIT


class _PayloadTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    """Reject an oversized request with a problem+json 413 before the app sees the body."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = limit_for_path(scope.get("path", ""), scope.get("method", ""))
        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = 0
                if declared > limit:
                    await _reject(send, limit)
                    return
                break
        received = 0
        started = False

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _PayloadTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _PayloadTooLarge:
            if not started:
                await _reject(send, limit)


def _problem(limit: int) -> bytes:
    return json.dumps(
        {
            "type": "https://fact-spreader.org/problems/payload_too_large",
            "title": "Payload too large",
            "status": 413,
            "detail": "The request body is larger than this endpoint accepts.",
            "code": "payload_too_large",
            "limit_bytes": limit,
        }
    ).encode("utf-8")


async def _reject(send: Send, limit: int) -> None:
    body = _problem(limit)
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/problem+json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
