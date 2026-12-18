"""SSRF guard and readable-text extraction (AGENTS.md invariant 14)."""

from __future__ import annotations

import socket

import pytest
from app.services.input_reader import (
    UrlFetchError,
    UrlSafetyError,
    _extract_html,
    sniff_media_type,
    validate_public_url,
)

_HTML = b"<html><head><title>Public page</title></head><body><p>Body.</p></body></html>"


class _CappedOutboundHTTP:
    """Test double base: the reader streams through ``request_capped`` since finding H5."""

    async def request_capped(self, method: str, url: str, *, max_bytes: int, **_kwargs: object):
        response = await self.request(method, url, **_kwargs)  # type: ignore[attr-defined]
        return response.status_code, dict(response.headers), response.content


def _fake_resolver(mapping: dict[str, list[str]]):
    """Return an async resolver for ``mapping`` plus the (host, port) calls it received."""
    calls: list[tuple[str, int]] = []

    async def resolve(host: str, port: int, **_kwargs: object) -> list[tuple[object, ...]]:
        calls.append((host, port))
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))
            for address in mapping[host]
        ]

    return resolve, calls


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:169.254.169.254]/",
        "http://localhost/",
        "http://metadata.google.internal/",
        "file:///etc/passwd",
        "http://user:pass@example.com/",
    ],
)
def test_non_public_and_unsafe_urls_are_rejected(url: str) -> None:
    with pytest.raises(UrlSafetyError):
        validate_public_url(url)


def test_a_public_ip_literal_is_accepted() -> None:
    validate_public_url("https://93.184.216.34/")


def test_html_extraction_skips_scripts_and_keeps_title() -> None:
    html = b"""
    <html><head><title>Fixture page</title><style>body{}</style></head>
    <body><script>steal()</script><p>First paragraph.</p><p>Second &amp; last.</p></body>
    </html>
    """
    text, title = _extract_html(html)
    assert title == "Fixture page"
    assert "First paragraph." in text
    assert "Second & last." in text
    assert "steal" not in text
    assert "body{}" not in text


def test_sniff_media_type_prefers_content_signatures_over_headers() -> None:
    assert sniff_media_type(b"%PDF-1.7\n...", "text/plain") == "application/pdf"
    assert (
        sniff_media_type(
            b"<!doctype html><html><body>Body</body></html>", "application/octet-stream"
        )
        == "text/html"
    )
    assert (
        sniff_media_type(b"\x89PNG\r\n\x1a\n" + b"0" * 8, "application/octet-stream") == "image/png"
    )
    assert sniff_media_type(b"plain text", "text/plain") == "text/plain"


def test_fetch_readable_parses_a_pdf_mislabeled_as_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    class PdfHTTP(_CappedOutboundHTTP):
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def request(self, method: str, url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"Content-Type": "text/plain"},
                content=b"%PDF-1.7\nnot really a PDF",
                request=httpx.Request(method, url),
            )

    monkeypatch.setattr(input_reader, "OutboundHTTP", PdfHTTP)
    monkeypatch.setattr(
        input_reader,
        "_extract_pdf_full",
        lambda _data, _settings=None: input_reader.ExtractedContent(
            text="PDF body", title=None, extraction={"engine": "pypdf"}
        ),
    )
    page = asyncio.run(input_reader.fetch_readable("http://93.184.216.34/", Settings()))
    assert page.text == "PDF body"
    assert page.content_type == "application/pdf"
    assert page.extraction["engine"] == "pypdf"


def test_fetch_readable_parses_html_mislabeled_as_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    html = b"<html><head><title>Mislabeled</title></head><body><p>Body.</p></body></html>"

    class HtmlHTTP(_CappedOutboundHTTP):
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def request(self, method: str, url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"Content-Type": "application/octet-stream"},
                content=html,
                request=httpx.Request(method, url),
            )

    monkeypatch.setattr(input_reader, "OutboundHTTP", HtmlHTTP)
    page = asyncio.run(input_reader.fetch_readable("http://93.184.216.34/", Settings()))
    assert page.text == "Body."
    assert page.title == "Mislabeled"
    assert page.content_type == "text/html"


def test_fetch_readable_rejects_an_image_even_when_declared_as_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    class ImageHTTP(_CappedOutboundHTTP):
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def request(self, method: str, url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"Content-Type": "application/octet-stream"},
                content=b"\x89PNG\r\n\x1a\n" + b"0" * 8,
                request=httpx.Request(method, url),
            )

    monkeypatch.setattr(input_reader, "OutboundHTTP", ImageHTTP)
    with pytest.raises(UrlFetchError, match="image"):
        asyncio.run(input_reader.fetch_readable("http://93.184.216.34/", Settings()))


def test_html_extraction_records_trafilatura_provenance() -> None:
    from app.core.config import Settings
    from app.services import input_reader

    html = b"""<!doctype html><html><head><title>Provenance</title></head><body>
    <main><article><h1>Article</h1><p>This article body is long enough to be kept.</p>
    <p>A second paragraph keeps the candidate above the minimum length.</p></article></main>
    </body></html>"""
    parsed = input_reader._extract_html_full(html, Settings(html_main_content_enabled=True))
    assert parsed.extraction["engine"] == "trafilatura"
    assert parsed.extraction["fallback"] is False
    assert parsed.extraction["main_content_flag"] is True
    assert parsed.extraction["version"]


def test_html_fallback_records_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import Settings
    from app.services import input_reader

    html = (
        b"<html><body><p>A sufficiently long article paragraph for the fallback.</p></body></html>"
    )
    monkeypatch.setattr(input_reader, "_main_content_markdown", lambda _content: "short")
    parsed = input_reader._extract_html_full(html, Settings(html_main_content_enabled=True))
    assert parsed.extraction["engine"] == "legacy_html"
    assert parsed.extraction["fallback"] is True
    assert parsed.extraction["reason"] == "candidate_too_short"


def test_html_main_content_flag_removes_boilerplate_and_keeps_tables() -> None:
    from app.core.config import Settings

    html = b"""<!doctype html>
    <html><head><title>Housing report</title>
    <meta name="author" content="Fixture Desk">
    <script>window.tracker = 'not content';</script>
    </head><body>
    <header><nav>Home | Politics | About</nav></header>
    <div>We use cookies. Accept all.</div>
    <main><article><h1>Rents rose sharply</h1>
    <p>Rents rose by 4 percent in 2025.</p>
    <h2>Regional detail</h2>
    <p>Berlin and Munich are compared below.</p>
    <table><tr><th>City</th><th>Change</th></tr>
    <tr><td>Berlin</td><td>5%</td></tr></table>
    </article></main>
    <footer>Subscribe to our newsletter.</footer>
    </body></html>
    """
    text, title = _extract_html(html, Settings(html_main_content_enabled=True))
    assert title == "Housing report"
    assert "Rents rose by 4 percent in 2025." in text
    assert "| City | Change |" in text
    assert "Home | Politics | About" not in text
    assert "We use cookies" not in text
    assert "Subscribe to our newsletter" not in text


def test_html_main_content_flag_is_off_by_default() -> None:
    from app.core.config import Settings

    html = b"<html><body><p>Article.</p><div>We use cookies.</div></body></html>"
    text, _title = _extract_html(html, Settings())
    assert "We use cookies." in text


def test_html_main_content_falls_back_when_the_candidate_is_too_short(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import Settings
    from app.services import input_reader

    html = b"""
    <html><body><p>Rents rose by 4 percent in 2025.</p>
    <div>We use cookies.</div></body></html>
    """
    monkeypatch.setattr(input_reader, "_main_content_markdown", lambda _content: "short")
    text, _title = _extract_html(html, Settings(html_main_content_enabled=True))
    assert "Rents rose by 4 percent in 2025." in text
    assert "We use cookies." in text


def test_html_main_content_recovers_a_dropped_article_paragraph(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import Settings
    from app.services import input_reader

    html = (
        b"<html><body><article>"
        b"<p>This paragraph is the visible article introduction and should survive.</p>"
        b"<p>The critical paragraph about climate impacts was dropped by the candidate "
        b"and must be recovered.</p>"
        b"</article><footer><p>Footer text must not be recovered.</p></footer></body></html>"
    )
    candidate = "# Article\n\n" + "x" * 160
    monkeypatch.setattr(input_reader, "_main_content_markdown", lambda _content: candidate)
    text, _title = _extract_html(html, Settings(html_main_content_enabled=True))
    assert "critical paragraph about climate impacts" in text
    assert "Footer text must not be recovered." not in text


def test_html_main_content_does_not_recover_related_link_lists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import Settings
    from app.services import input_reader

    html = b"""
    <html><body><article>
    <p>This paragraph is the visible article introduction and should survive.</p>
    <ul><li>Related publication that is not article prose and should not be recovered.</li></ul>
    </article></body></html>
    """
    monkeypatch.setattr(
        input_reader, "_main_content_markdown", lambda _content: "# Article\n\n" + "x" * 160
    )
    text, _title = _extract_html(html, Settings(html_main_content_enabled=True))
    assert "Related publication" not in text


def test_html_main_content_appends_a_table_the_candidate_dropped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import Settings
    from app.services import input_reader

    html = b"""
    <html><body><p>Rents rose by 4 percent in 2025.</p>
    <table><tr><th>City</th><th>Change</th></tr>
    <tr><td>Berlin</td><td>5%</td></tr></table></body></html>
    """
    monkeypatch.setattr(
        input_reader,
        "_main_content_markdown",
        lambda _content: "Rents rose by 4 percent in 2025.\n\nRegional detail.\n" + "x" * 100,
    )
    text, _title = _extract_html(html, Settings(html_main_content_enabled=True))
    assert "| City | Change |" in text
    assert "| Berlin | 5% |" in text


def test_a_redirect_to_a_private_address_is_rejected() -> None:
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    class RedirectingHTTP(_CappedOutboundHTTP):
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def request(self, method: str, url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                302,
                headers={"Location": "http://127.0.0.1/internal/llm/v1/chat"},
                request=httpx.Request(method, url),
            )

    original = input_reader.OutboundHTTP
    input_reader.OutboundHTTP = RedirectingHTTP  # type: ignore[assignment]
    try:
        with pytest.raises(input_reader.UrlSafetyError):
            asyncio.run(input_reader.fetch_readable("http://93.184.216.34/", Settings()))
    finally:
        input_reader.OutboundHTTP = original  # type: ignore[assignment]


def test_fetch_readable_keeps_the_original_response_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    html = b"<html><head><title>Stored original</title></head><body><p>Body.</p></body></html>"

    class StaticHTTP(_CappedOutboundHTTP):
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def request(self, method: str, url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                content=html,
                request=httpx.Request(method, url),
            )

    monkeypatch.setattr(input_reader, "OutboundHTTP", StaticHTTP)
    page = asyncio.run(input_reader.fetch_readable("http://93.184.216.34/", Settings()))
    assert page.raw_bytes == html
    assert page.content_type == "text/html"
    assert page.size_bytes == len(html)


def test_a_hostname_resolving_to_a_private_address_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket

    from app.services.input_reader import UrlSafetyError, validate_public_url

    def fake_getaddrinfo(host: str, *args: object, **kwargs: object) -> list[tuple]:
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 0)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(UrlSafetyError):
        validate_public_url("https://rebind.test/report")


def test_fetch_readable_uses_ocr_for_a_scanned_pdf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader
    from app.services.pdf_ocr import PdfOcr

    class PdfHTTP(_CappedOutboundHTTP):
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def request(self, method: str, url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"Content-Type": "application/pdf"},
                content=b"%PDF-1.7\nscanned bytes",
                request=httpx.Request(method, url),
            )

    async def fake_ocr(*_args: object, **_kwargs: object) -> PdfOcr:
        return PdfOcr(text="OCR body.", pages=[1], detected_pages=[1])

    monkeypatch.setattr(input_reader, "OutboundHTTP", PdfHTTP)
    monkeypatch.setattr(
        input_reader,
        "_extract_pdf_full",
        lambda _data, _settings=None: input_reader.ExtractedContent(
            text="", title=None, extraction={"engine": "pypdf"}
        ),
    )
    monkeypatch.setattr("app.services.pdf_ocr.ocr_scanned_pdf", fake_ocr)

    page = asyncio.run(
        input_reader.fetch_readable(
            "http://93.184.216.34/",
            Settings(pdf_ocr_enabled=True, vision_enabled=True),
        )
    )

    assert page.text == "OCR body."
    assert page.extraction["engine"] == "pypdf+vision-ocr"
    assert page.extraction["ocr_pages"] == 1
    assert page.extraction["fallback"] is True


@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.7",
        "127.0.0.1",
        "169.254.169.254",
        "fd00:ec2::254",
        "192.168.1.1",
        # IPv4-embedding IPv6 ranges: NAT64/6to4 can reach the encoded IPv4 host.
        "64:ff9b::7f00:1",
        "64:ff9b::a9fe:a9fe",
        "2002:7f00:1::",
    ],
)
def test_fetch_readable_refuses_a_private_resolution_before_connecting(address: str) -> None:
    """H1: a hostname answer in a private or link-local range is refused, not connected to."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    resolver, calls = _fake_resolver({"internal.example": [address]})
    connected: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        connected.append(request)
        return httpx.Response(200, content=_HTML)

    with pytest.raises(UrlSafetyError):
        asyncio.run(
            input_reader.fetch_readable(
                "https://internal.example/report",
                Settings(),
                resolver=resolver,
                transport=httpx.MockTransport(handler),
            )
        )
    assert calls == [("internal.example", 443)]
    assert connected == []


def test_fetch_readable_refuses_a_partially_public_dns_answer() -> None:
    """H1: a mixed answer is refused wholesale; the public address is not silently picked."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    resolver, calls = _fake_resolver({"rebind.example": ["93.184.216.34", "10.0.0.7"]})
    connected: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        connected.append(request)
        return httpx.Response(200, content=_HTML)

    with pytest.raises(UrlSafetyError):
        asyncio.run(
            input_reader.fetch_readable(
                "https://rebind.example/report",
                Settings(),
                resolver=resolver,
                transport=httpx.MockTransport(handler),
            )
        )
    assert calls == [("rebind.example", 443)]
    assert connected == []


def test_fetch_readable_connects_to_the_validated_address_with_the_public_host() -> None:
    """H1: the request goes to the checked IP with the original Host header and TLS SNI."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    resolver, calls = _fake_resolver({"public.example": ["93.184.216.34"]})
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, headers={"Content-Type": "text/html"}, content=_HTML)

    page = asyncio.run(
        input_reader.fetch_readable(
            "https://public.example/report?q=1",
            Settings(),
            resolver=resolver,
            transport=httpx.MockTransport(handler),
        )
    )
    assert calls == [("public.example", 443)]
    request = seen[0]
    assert request.url.host == "93.184.216.34"
    assert request.url.path == "/report"
    assert request.url.query == b"q=1"
    assert request.headers["Host"] == "public.example"
    assert request.extensions["sni_hostname"] == "public.example"
    assert page.url == "https://public.example/report?q=1"
    assert page.text == "Body."


@pytest.mark.parametrize("hostname", ["straße.attacker.example"])
def test_a_non_ascii_hostname_is_refused_before_any_resolution(hostname: str) -> None:
    """H1 regression: IDNA 2003 'strasse' vs IDNA 2008 'xn--strae-oqa' must never split."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    encoded = hostname.encode("idna").decode("ascii")
    resolver, calls = _fake_resolver({hostname: ["93.184.216.34"], encoded: ["93.184.216.34"]})
    connected: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        connected.append(request)
        return httpx.Response(200, content=_HTML)

    with pytest.raises(UrlSafetyError):
        validate_public_url(f"http://{hostname}/report")
    with pytest.raises(UrlSafetyError):
        asyncio.run(
            input_reader.fetch_readable(
                f"http://{hostname}/report",
                Settings(),
                resolver=resolver,
                transport=httpx.MockTransport(handler),
            )
        )
    assert calls == []
    assert connected == []


def test_an_ascii_punycode_hostname_is_resolved_verbatim() -> None:
    """An already-encoded punycode name is unambiguous, so it is checked and pinned normally."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    resolver, calls = _fake_resolver({"xn--strae-oqa.example": ["93.184.216.34"]})
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, headers={"Content-Type": "text/html"}, content=_HTML)

    asyncio.run(
        input_reader.fetch_readable(
            "https://xn--strae-oqa.example/",
            Settings(),
            resolver=resolver,
            transport=httpx.MockTransport(handler),
        )
    )
    assert calls == [("xn--strae-oqa.example", 443)]
    assert seen[0].url.host == "93.184.216.34"
    assert seen[0].headers["Host"] == "xn--strae-oqa.example"


def test_fetch_readable_refuses_a_redirect_to_a_private_destination() -> None:
    """H1: a redirect target is resolved and checked before it is fetched."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    resolver, calls = _fake_resolver(
        {"public.example": ["93.184.216.34"], "internal.example": ["169.254.169.254"]}
    )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            302, headers={"Location": "https://internal.example/latest/meta-data/"}
        )

    with pytest.raises(UrlSafetyError):
        asyncio.run(
            input_reader.fetch_readable(
                "https://public.example/start",
                Settings(),
                resolver=resolver,
                transport=httpx.MockTransport(handler),
            )
        )
    assert calls == [("public.example", 443), ("internal.example", 443)]
    assert len(seen) == 1
    assert seen[0].url.host == "93.184.216.34"


def test_fetch_readable_revalidates_and_repins_each_redirect() -> None:
    """H1: each redirect is resolved once and the redirected request is pinned to that answer."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    resolver, calls = _fake_resolver(
        {"first.example": ["93.184.216.34"], "second.example": ["1.1.1.1"]}
    )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(302, headers={"Location": "https://second.example/final"})
        return httpx.Response(200, headers={"Content-Type": "text/html"}, content=_HTML)

    page = asyncio.run(
        input_reader.fetch_readable(
            "https://first.example/start",
            Settings(),
            resolver=resolver,
            transport=httpx.MockTransport(handler),
        )
    )
    assert calls == [("first.example", 443), ("second.example", 443)]
    assert [request.url.host for request in seen] == ["93.184.216.34", "1.1.1.1"]
    assert [request.headers["Host"] for request in seen] == ["first.example", "second.example"]
    assert [request.extensions["sni_hostname"] for request in seen] == [
        "first.example",
        "second.example",
    ]
    assert page.url == "https://second.example/final"


def test_fetch_readable_follows_a_doi_redirect_chain_of_four_hops() -> None:
    """A DOI can cross several redirects before its landing page is served."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    resolver, _calls = _fake_resolver({"public.example": ["93.184.216.34"]})
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) <= 4:
            return httpx.Response(302, headers={"Location": f"/hop{len(seen)}"})
        return httpx.Response(200, headers={"Content-Type": "text/html"}, content=_HTML)

    page = asyncio.run(
        input_reader.fetch_readable(
            "https://public.example/doi",
            Settings(),
            resolver=resolver,
            transport=httpx.MockTransport(handler),
        )
    )
    assert len(seen) == 5
    assert page.url == "https://public.example/hop4"
    assert "Body." in page.text


def test_fetch_readable_still_caps_a_redirect_loop() -> None:
    """More redirects than the budget must remain a fetch error, not an endless loop."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    resolver, _calls = _fake_resolver({"public.example": ["93.184.216.34"]})
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(302, headers={"Location": "/next"})

    with pytest.raises(UrlFetchError, match="redirected more than 8 times"):
        asyncio.run(
            input_reader.fetch_readable(
                "https://public.example/start",
                Settings(),
                resolver=resolver,
                transport=httpx.MockTransport(handler),
            )
        )
    assert len(seen) == 9


def test_fetch_readable_explains_a_blocked_http_403() -> None:
    """A publisher's bot block should tell the submitter what to do next."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    resolver, _calls = _fake_resolver({"public.example": ["93.184.216.34"]})

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, content=b"blocked")

    with pytest.raises(UrlFetchError, match=r"HTTP 403.*upload the file instead"):
        asyncio.run(
            input_reader.fetch_readable(
                "https://public.example/article",
                Settings(),
                resolver=resolver,
                transport=httpx.MockTransport(handler),
            )
        )


def test_fetch_readable_refuses_a_cookie_absent_200_interstitial() -> None:
    """A cookie-less publisher page with status 200 is not the article and must fail."""
    import asyncio

    import httpx
    from app.core.config import Settings
    from app.services import input_reader

    resolver, _calls = _fake_resolver({"public.example": ["93.184.216.34"]})
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/start":
            return httpx.Response(302, headers={"Location": "/action/cookieAbsent"})
        return httpx.Response(200, headers={"Content-Type": "text/html"}, content=_HTML)

    with pytest.raises(UrlFetchError, match="browser cookie"):
        asyncio.run(
            input_reader.fetch_readable(
                "https://public.example/start",
                Settings(),
                resolver=resolver,
                transport=httpx.MockTransport(handler),
            )
        )
    assert len(seen) == 2


def test_the_outbound_client_ignores_proxy_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Low finding: proxy env vars must not redirect an already checked connection."""
    import asyncio

    import httpx
    from app.core import http as http_module
    from app.core.http import OutboundHTTP

    captured: dict[str, object] = {}

    class RecordingClient:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

        async def __aenter__(self) -> RecordingClient:
            return self

        async def __aexit__(self, *_exc: object) -> bool:
            return False

        async def request(self, method: str, url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(200, request=httpx.Request(method, url))

    monkeypatch.setattr(http_module.httpx, "AsyncClient", RecordingClient)
    asyncio.run(OutboundHTTP(timeout=1.0).request("GET", "http://proxy-env.test/resource"))
    assert captured["trust_env"] is False
    assert captured["follow_redirects"] is False


def test_the_circuit_breaker_is_shared_per_origin_across_instances() -> None:
    """Low finding: fetch_readable builds a new client per call, so the breaker must be shared."""
    import asyncio

    import httpx
    from app.core import http as http_module
    from app.core.config import Settings
    from app.core.http import OutboundHTTP
    from app.services import input_reader

    http_module._shared_breaker.cache_clear()
    assert OutboundHTTP().breaker_for("https://shared-breaker.test") is OutboundHTTP().breaker_for(
        "https://shared-breaker.test"
    )

    resolver, _calls = _fake_resolver({"public.example": ["93.184.216.34"]})

    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    transport = httpx.MockTransport(failing_handler)
    try:
        for _ in range(5):
            with pytest.raises(UrlFetchError):
                asyncio.run(
                    input_reader.fetch_readable(
                        "https://public.example/report",
                        Settings(),
                        resolver=resolver,
                        transport=transport,
                    )
                )
        # The breaker is open; the reader maps it to a fetch error instead of letting
        # CircuitOpenError escape as an unhandled 500 (retest regression).
        with pytest.raises(UrlFetchError, match="temporarily unavailable"):
            asyncio.run(
                input_reader.fetch_readable(
                    "https://public.example/report",
                    Settings(),
                    resolver=resolver,
                    transport=transport,
                )
            )
    finally:
        http_module._shared_breaker.cache_clear()
