"""Outbound federation client: signed GETs against a peer (PROTOCOL §17.3 to §17.4).

Every call is signed with this instance's active key. The transport is injectable so the
two-instance harness can route requests between two ASGI apps without opening a socket.
"""

from __future__ import annotations

import asyncio
import contextlib
import random
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import Settings
from app.db.models import FederationPeer, InstanceSigningKey
from app.services.federation.identity import decrypt_private_key
from app.services.federation.net import prepare_target
from app.services.federation.signature import new_nonce, sign_headers


class FederationClientError(Exception):
    def __init__(
        self,
        code: str,
        detail: str,
        *,
        status: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status = status
        self.retryable = retryable


class FederationClient:
    def __init__(
        self,
        *,
        settings: Settings,
        instance_id: str,
        key_row: InstanceSigningKey,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._keyid = f"{instance_id}/{key_row.kid}"
        self._private_key = decrypt_private_key(settings, key_row)
        self._transport = transport
        self._timeout = httpx.Timeout(
            settings.federation_request_timeout_seconds, connect=10.0, read=30.0
        )
        self._attempts = max(1, settings.federation_retry_attempts)
        self._retry_base = max(0.0, settings.federation_retry_base_seconds)

    def _headers(self, url: str) -> dict[str, str]:
        return sign_headers(
            "GET",
            url,
            private_key=self._private_key,
            keyid=self._keyid,
            nonce=new_nonce(),
        )

    def _backoff(self, attempt: int) -> float:
        if self._retry_base == 0:
            return 0.0
        delay: float = self._retry_base * float(2**attempt) * (0.5 + random.random() / 2.0)
        return delay

    async def _get(
        self, peer: FederationPeer, path: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        url = f"{peer.base_url.rstrip('/')}{path}"
        if params:
            query = urlencode({key: value for key, value in params.items() if value is not None})
            url = f"{url}?{query}"
        for attempt in range(self._attempts):
            try:
                send_url, extra_headers, extensions = await prepare_target(
                    url, settings=self._settings, transport=self._transport
                )
                async with httpx.AsyncClient(
                    timeout=self._timeout,
                    transport=self._transport,
                    follow_redirects=False,
                ) as client:
                    response = await client.get(
                        send_url,
                        headers={**extra_headers, **self._headers(url)},
                        extensions=extensions,
                    )
            except httpx.HTTPError as exc:
                if attempt + 1 < self._attempts:
                    await asyncio.sleep(self._backoff(attempt))
                    continue
                raise FederationClientError(
                    "peer_unavailable",
                    f"The peer could not be reached: {type(exc).__name__}",
                    retryable=True,
                ) from exc
            if response.status_code == 200:
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise FederationClientError(
                        "peer_unavailable",
                        "The peer answered with invalid JSON.",
                        retryable=True,
                    ) from exc
                if not isinstance(payload, dict):
                    raise FederationClientError(
                        "peer_unavailable", "The peer answered with an invalid object."
                    )
                return payload
            code = "peer_unavailable"
            detail = f"The peer answered {response.status_code}."
            try:
                problem = response.json()
                if isinstance(problem, dict):
                    code = str(problem.get("code") or code)
                    detail = str(problem.get("detail") or detail)
            except ValueError:
                pass
            retryable = response.status_code >= 500 or response.status_code == 429
            error = FederationClientError(
                code, detail, status=response.status_code, retryable=retryable
            )
            if attempt + 1 >= self._attempts:
                raise error
            if response.status_code == 429:
                delay = self._backoff(attempt)
                with contextlib.suppress(ValueError):
                    delay = max(0.0, min(float(response.headers.get("Retry-After", "")), 10.0))
                await asyncio.sleep(delay)
                continue
            if response.status_code >= 500:
                await asyncio.sleep(self._backoff(attempt))
                continue
            raise error
        raise FederationClientError("peer_unavailable", "The peer did not answer.")

    async def manifest(
        self, peer: FederationPeer, *, include_interpretations: bool = False
    ) -> dict[str, Any]:
        params = {"include_interpretations": "true"} if include_interpretations else None
        return await self._get(peer, "/v1/federation/manifest", params)

    async def changes(
        self,
        peer: FederationPeer,
        *,
        cursor: str | None,
        limit: int,
        include_interpretations: bool = False,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"cursor": cursor, "limit": limit}
        if include_interpretations:
            params["include_interpretations"] = "true"
        return await self._get(peer, "/v1/federation/changes", params)

    async def document(
        self,
        peer: FederationPeer,
        document_id: str,
        *,
        include_interpretations: bool = False,
    ) -> dict[str, Any]:
        params = {"include_interpretations": "true"} if include_interpretations else None
        return await self._get(peer, f"/v1/federation/documents/{document_id}", params)
