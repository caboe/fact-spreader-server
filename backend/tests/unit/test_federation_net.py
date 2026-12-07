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
