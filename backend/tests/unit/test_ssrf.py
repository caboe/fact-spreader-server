"""SSRF guard and readable-text extraction (AGENTS.md invariant 14)."""

from __future__ import annotations

import pytest
from app.services.input_reader import (
    UrlFetchError,
    UrlSafetyError,
    _extract_html,
    sniff_media_type,
    validate_public_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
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

    class PdfHTTP:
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
        lambda _data: input_reader.ExtractedContent(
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

    class HtmlHTTP:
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

    class ImageHTTP:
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

    class RedirectingHTTP:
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

    class StaticHTTP:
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

    class PdfHTTP:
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
        lambda _data: input_reader.ExtractedContent(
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
