"""Outbound address guard for federation requests (PROTOCOL §17.5, §14).

A peer URL must not let the instance reach itself, the cloud metadata service or another
private host. The host is resolved once and the connection is made to the checked address,
so a second DNS answer cannot redirect the request.

The rule is deny-by-default: an address is allowed only when ``ipaddress`` calls it
globally routable, because that single flag refuses every private, loopback, link-local,
reserved, unspecified and shared (CGNAT) range. Two address classes that ``is_global``
gets wrong are unwrapped to the IPv4 address they embed (IPv4-mapped and NAT64), so
``::ffff:100.64.0.1`` or ``64:ff9b::10.0.0.1`` cannot smuggle a private peer past the
guard.

The operator can allowlist explicit CIDRs for a legitimate LAN peer (a standalone
deployment says so in the handbook). An allowlist entry is only accepted when it lies
entirely inside local space (RFC 1918, loopback, link-local, IPv6 unique-local); an entry
covering the default route, a public range or a shared/benchmarking range is ignored.
That keeps the allowlist from becoming a bypass for every other address.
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
type IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
type IpNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

# The only address space an operator may allowlist. A CIDR that is not a subnet of one of
# these entries is ignored, so ``0.0.0.0/0``, ``::/0``, a public /24 or CGNAT cannot turn
# the allowlist into a general bypass.
_LOCAL_NETWORKS: tuple[IpNetwork, ...] = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)
# Well-known IPv6 prefixes that embed an IPv4 target. ``is_global`` on such an address
# describes the transition prefix, not the IPv4 host that is actually reached.
_IPV4_EMBEDDING_NETWORKS: tuple[IpNetwork, ...] = (
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64 well-known prefix (RFC 6052)
)


def _in_network(ip: IpAddress, network: IpNetwork) -> bool:
    """``ip in network`` with the address families matching, for the type checker."""
    if isinstance(ip, ipaddress.IPv4Address) and isinstance(network, ipaddress.IPv4Network):
        return ip in network
    if isinstance(ip, ipaddress.IPv6Address) and isinstance(network, ipaddress.IPv6Network):
        return ip in network
    return False


def _embedded_ipv4(ip: IpAddress) -> IpAddress:
    """Unwrap an IPv4-mapped or NAT64 IPv6 address to the IPv4 host it reaches."""
    if not isinstance(ip, ipaddress.IPv6Address):
        return ip
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if any(_in_network(ip, network) for network in _IPV4_EMBEDDING_NETWORKS):
        return ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
    return ip


def allowed_private_networks(settings: Settings) -> tuple[IpNetwork, ...]:
    """The configured allowlist entries that are valid local-space CIDRs.

    Invalid strings and over-broad entries are dropped (fail closed). The setting is read
    on every check because the test suite and the operator configuration both adjust it.
    """
    networks: list[IpNetwork] = []
    for raw in settings.federation_allowed_private_cidrs:
        try:
            network = ipaddress.ip_network(str(raw).strip(), strict=False)
        except ValueError:
            continue
        if any(other == network for other in networks):
            continue
        if not _is_local_network(network):
            continue
        networks.append(network)
    return tuple(networks)


def _is_local_network(network: IpNetwork) -> bool:
    """Whether the entry lies entirely inside local space (no public or CGNAT subnet)."""
    if isinstance(network, ipaddress.IPv4Network):
        return any(
            isinstance(local, ipaddress.IPv4Network) and network.subnet_of(local)
            for local in _LOCAL_NETWORKS
        )
    return any(
        isinstance(local, ipaddress.IPv6Network) and network.subnet_of(local)
        for local in _LOCAL_NETWORKS
    )


def address_allowed(address: str, settings: Settings) -> bool:
    """Whether the instance may connect to this resolved peer address."""
    try:
        ip = _embedded_ipv4(ipaddress.ip_address(address))
    except ValueError:
        return False
    if any(_in_network(ip, network) for network in allowed_private_networks(settings)):
        return True
    # ``is_global`` alone admits IPv6 multicast in some Python releases; require a real
    # globally routable unicast address. The embedding unwrap above ran first, so
    # ``::ffff:10.0.0.1`` is judged as 10.0.0.1 and refused.
    return ip.is_global and not ip.is_multicast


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
