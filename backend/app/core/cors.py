"""CORS for the token-authenticated LightRAG-compatible retrieval route (PROTOCOL §5.5).

Browser extensions carry an ``Origin`` header (``chrome-extension://…`` or
``moz-extension://…``) that often is not in ``CORS_EXTENSION_ORIGINS`` (extension IDs can
vary between profiles or unpacked builds). Stock LightRAG answers these clients with
``Access-Control-Allow-Origin: *``. Unlike cookie-authenticated endpoints, ``/query``
authenticates tokens from headers only (Bearer or ``X-API-Key``) and CSRF-protected
session cookies are never sufficient for it, so a non-credentialed ``*`` is safe here.
This outermost middleware answers preflights itself and rewrites response CORS headers
on these exact paths so the session CORS policy never produces duplicate origin headers.
"""

from __future__ import annotations

from collections.abc import Iterable

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

QUERY_PATHS: tuple[str, ...] = ("/query", "/query/", "/v1/query", "/v1/query/")

ALLOW_HEADERS = b"Content-Type, Authorization, X-API-Key"
ALLOW_METHODS = b"POST, OPTIONS"


class TokenCorsMiddleware:
    """Allow non-credentialed cross-origin browser calls to the ``/query`` routes."""

    def __init__(self, app: ASGIApp, paths: Iterable[str] = QUERY_PATHS) -> None:
        self.app = app
        self.paths = frozenset(paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") not in self.paths:
            await self.app(scope, receive, send)
            return
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        if b"origin" not in headers:
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "")).upper()
        if method == "OPTIONS" and b"access-control-request-method" in headers:
            response = PlainTextResponse(
                "",
                status_code=200,
                headers={
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": ALLOW_METHODS.decode("ascii"),
                    "Access-Control-Allow-Headers": ALLOW_HEADERS.decode("ascii"),
                    "Access-Control-Max-Age": "600",
                    "Cache-Control": "no-store",
                },
            )
            await response(scope, receive, send)
            return

        async def send_with_star_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                filtered = [
                    (key, value)
                    for key, value in message.get("headers", [])
                    if not key.lower().startswith(b"access-control-")
                ]
                filtered.append((b"access-control-allow-origin", b"*"))
                message = {**message, "headers": filtered}
            await send(message)

        await self.app(scope, receive, send_with_star_cors)
