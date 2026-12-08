"""Private-address refusal, connect-to-checked-address and no redirects (PROTOCOL §17.5)."""

from __future__ import annotations

import httpx
import pytest
from app.core.config import Settings
from app.core.errors import AppError
from app.services.federation.net import (
    address_allowed,
    prepare_target,
    resolve_checked_address,
)
from app.services.federation.peers import (
    FederationFetchError,
    fetch_instance_document,
    normalize_base_url,
)
from pydantic import SecretStr


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": "test",
        "app_secret_key": SecretStr("test-app-secret-" + "x" * 32),
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _resolver(address: str):
    async def resolve(host: str, port: int, **kwargs: object) -> list[tuple[object, ...]]:
        return [(2, 1, 6, "", (address, port))]

    return resolve


def test_private_loopback_and_metadata_addresses_are_refused() -> None:
    settings = _settings()
    assert address_allowed("93.184.216.34", settings) is True
    for address in ("10.1.2.3", "172.16.0.1", "192.168.1.1", "127.0.0.1", "169.254.169.254"):
        assert address_allowed(address, settings) is False


def test_an_exact_private_cidr_allowlist_admits_a_lan_peer() -> None:
    settings = _settings(federation_allowed_private_cidrs=["10.20.0.0/16"])
    assert address_allowed("10.20.1.5", settings) is True
    assert address_allowed("10.21.1.5", settings) is False


@pytest.mark.asyncio
async def test_a_private_resolution_is_refused_unless_allowlisted() -> None:
    settings = _settings()
    with pytest.raises(AppError) as exc:
        await resolve_checked_address(
            "peer.test", 443, settings=settings, resolver=_resolver("10.0.0.5")
        )
    assert exc.value.code == "private_address_refused"
    allowlisted = _settings(federation_allowed_private_cidrs=["10.0.0.0/8"])
    assert (
        await resolve_checked_address(
            "peer.test", 443, settings=allowlisted, resolver=_resolver("10.0.0.5")
        )
        == "10.0.0.5"
    )


@pytest.mark.asyncio
async def test_the_request_connects_to_the_checked_address_with_the_public_host() -> None:
    settings = _settings()
    url, headers, extensions = await prepare_target(
        "https://peer.test/v1/instance?limit=1",
        settings=settings,
        transport=None,
        resolver=_resolver("93.184.216.34"),
    )
    assert url == "https://93.184.216.34/v1/instance?limit=1"
    assert headers == {"Host": "peer.test"}
    assert extensions == {"sni_hostname": "peer.test"}


@pytest.mark.asyncio
async def test_an_ipv6_address_keeps_the_host_header_brackets() -> None:
    settings = _settings()
    url, headers, extensions = await prepare_target(
        "https://[2606:4700:4700::1111]:8443/v1/instance",
        settings=settings,
        transport=None,
        resolver=_resolver("2606:4700:4700::1111"),
    )
    assert url == "https://[2606:4700:4700::1111]:8443/v1/instance"
    assert headers == {"Host": "[2606:4700:4700::1111]:8443"}
    assert extensions == {"sni_hostname": "2606:4700:4700::1111"}


@pytest.mark.asyncio
async def test_an_injected_transport_is_not_resolved_or_rewritten() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
    url, headers, extensions = await prepare_target(
        "http://peer.test/v1/instance", settings=_settings(), transport=transport
    )
    assert url == "http://peer.test/v1/instance"
    assert headers == {} and extensions == {}


@pytest.mark.asyncio
async def test_a_redirect_is_not_followed() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(302, headers={"Location": "https://elsewhere.test/"})

    settings = _settings()
    with pytest.raises(FederationFetchError) as exc:
        await fetch_instance_document(
            "https://peer.test",
            settings=settings,
            transport=httpx.MockTransport(handler),
        )
    assert calls == 1
    assert exc.value.code == "peer_unavailable"


def test_only_https_is_accepted_outside_the_test_override() -> None:
    with pytest.raises(AppError) as exc:
        normalize_base_url("http://peer.test", _settings())
    assert exc.value.code == "invalid_base_url"
    production = _settings(app_env="production", federation_allow_insecure_http=True)
    with pytest.raises(AppError):
        normalize_base_url("http://peer.test", production)
    assert normalize_base_url("https://peer.test", production) == "https://peer.test"


def test_cgnat_shared_address_space_is_never_a_peer() -> None:
    """FED-16: 100.64.0.0/10 is not RFC 1918, so ``is_private`` used to let it through."""
    settings = _settings()
    for address in ("100.64.0.1", "100.64.255.255", "100.127.255.254"):
        assert address_allowed(address, settings) is False


def test_an_ipv4_mapped_address_is_judged_as_the_ipv4_host_it_reaches() -> None:
    """FED-16: ``is_global`` is true for ``::ffff:…``, so the mapped IPv4 host decides."""
    settings = _settings()
    assert address_allowed("::ffff:100.64.0.1", settings) is False
    assert address_allowed("::ffff:10.0.0.1", settings) is False
    assert address_allowed("::ffff:127.0.0.1", settings) is False
    assert address_allowed("::ffff:93.184.216.34", settings) is True
    allowlisted = _settings(federation_allowed_private_cidrs=["10.20.0.0/16"])
    assert address_allowed("::ffff:10.20.1.5", allowlisted) is True
    assert address_allowed("::ffff:10.21.1.5", allowlisted) is False


def test_a_nat64_address_is_judged_as_the_ipv4_host_it_reaches() -> None:
    """FED-16: a transition prefix must not hide a private embedded IPv4 target."""
    settings = _settings()
    assert address_allowed("64:ff9b::a00:1", settings) is False  # embeds 10.0.0.1
    assert address_allowed("64:ff9b::7f00:1", settings) is False  # embeds 127.0.0.1
    assert address_allowed("64:ff9b::5db8:d822", settings) is True  # embeds 93.184.216.34


def test_ipv6_multicast_is_refused_even_though_is_global_says_true() -> None:
    settings = _settings()
    assert address_allowed("ff02::1", settings) is False
    assert address_allowed("224.0.0.1", settings) is False


def test_an_allowlist_entry_covering_the_default_route_is_ignored() -> None:
    """FED-17: ``0.0.0.0/0`` or ``::/0`` used to turn the allowlist into a bypass."""
    for cidr in ("0.0.0.0/0", "::/0"):
        settings = _settings(federation_allowed_private_cidrs=[cidr])
        assert address_allowed("10.1.2.3", settings) is False
        assert address_allowed("127.0.0.1", settings) is False
        assert address_allowed("fd00::1", settings) is False


def test_an_allowlist_entry_outside_local_space_is_ignored() -> None:
    """FED-17: a public range, a shared range and an invalid string must not allowlist."""
    for cidr in ("93.184.216.0/24", "100.64.0.0/10", "198.18.0.0/15", "not-a-cidr"):
        settings = _settings(federation_allowed_private_cidrs=[cidr])
        assert address_allowed("10.1.2.3", settings) is False
        assert address_allowed("100.64.0.1", settings) is False


def test_a_legitimate_small_private_cidr_allowlist_is_exact() -> None:
    """FED-17: a validated /24 admits its own addresses only."""
    settings = _settings(federation_allowed_private_cidrs=["10.20.3.0/24"])
    assert address_allowed("10.20.3.7", settings) is True
    assert address_allowed("10.20.4.7", settings) is False
    assert address_allowed("10.1.2.3", settings) is False


def test_an_overlapping_subnet_is_itself_a_valid_local_allowlist_entry() -> None:
    settings = _settings(federation_allowed_private_cidrs=["10.0.0.0/8", "10.20.3.0/24"])
    assert address_allowed("10.20.3.7", settings) is True
    assert address_allowed("10.21.3.7", settings) is True
    assert address_allowed("192.168.1.1", settings) is False


@pytest.mark.asyncio
async def test_a_cgnat_resolution_is_refused() -> None:
    settings = _settings()
    with pytest.raises(AppError) as exc:
        await resolve_checked_address(
            "peer.test", 443, settings=settings, resolver=_resolver("100.64.0.9")
        )
    assert exc.value.code == "private_address_refused"
