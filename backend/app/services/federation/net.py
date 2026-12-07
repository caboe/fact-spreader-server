"""Outbound address guard for federation requests (PROTOCOL §17.5, §14).

A peer URL must not let the instance reach itself, the cloud metadata service or another
private host. The host is resolved once and the connection is made to the checked address,
so a second DNS answer cannot redirect the request. The operator can allowlist exact CIDRs
for a legitimate LAN peer; the allowlist is not a bypass for other private ranges.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.core.config import Settings
from app.core.errors import AppError

Resolver = Callable[..., Awaitable[list[tuple[Any, ...]]]]


def address_allowed(address: str, settings: Settings) -> bool:
    ip = ipaddress.ip_address(address)
    for cidr in settings.federation_allowed_private_cidrs:
        try:
            if ip in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    if ip.is_private or ip.is_loopback or ip.is_link_local:
        return False
    return not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


async def resolve_checked_address(
    host: str,
    port: int,
    *,
    settings: Settings,
    resolver: Resolver | None = None,
) -> str:
    """Resolve a host and return the first allowed address; refuse when none is allowed."""
    resolve = resolver or _system_resolver
    try:
        infos = await resolve(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise AppError(422, "invalid_base_url", "The peer host does not resolve.") from exc
    addresses: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if isinstance(sockaddr, tuple) and sockaddr:
            address = str(sockaddr[0])
            if address not in addresses:
                addresses.append(address)
    if not addresses:
        raise AppError(422, "invalid_base_url", "The peer host does not resolve.")
    for address in addresses:
        if address_allowed(address, settings):
            return address
    raise AppError(
        422,
        "private_address_refused",
        "The peer resolves to a private or link-local address. Add its exact CIDR to "
        "FEDERATION_ALLOWED_PRIVATE_CIDRS if this is a deliberate LAN peer.",
    )


async def _system_resolver(*args: Any, **kwargs: Any) -> list[tuple[Any, ...]]:
    import asyncio

    return await asyncio.get_running_loop().getaddrinfo(*args, **kwargs)


async def prepare_target(
    url: str,
    *,
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    resolver: Resolver | None = None,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    """Return the URL to connect to, extra headers and request extensions.

    With an injected transport (the two-instance test harness) the URL is left alone; in
    production the request goes to the checked IP with the public ``Host`` and TLS SNI.
    """
    if transport is not None:
        return url, {}, {}
    parsed = urlsplit(url)
    host = parsed.hostname
    if not host:
        raise AppError(422, "invalid_base_url", "The peer URL has no host.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    address = await resolve_checked_address(host, port, settings=settings, resolver=resolver)
    netloc = f"[{address}]" if ":" in address else address
    if parsed.port:
        netloc = f"{netloc}:{parsed.port}"
    send_url = urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, ""))
    authority_host = f"[{host}]" if ":" in host else host
    authority = authority_host if parsed.port is None else f"{authority_host}:{parsed.port}"
    headers = {"Host": authority}
    extensions: dict[str, Any] = {"sni_hostname": host} if parsed.scheme == "https" else {}
    return send_url, headers, extensions
