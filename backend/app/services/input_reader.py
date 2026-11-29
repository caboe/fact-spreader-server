"""SSRF-guarded URL reader for check inputs (AGENTS.md invariant 14, PURPOSE §3.1).

A URL submitted for checking is subject matter, never a corpus document. The guard resolves
the host before connecting, rejects non-public addresses and private DNS answers, validates
redirect targets again, caps the body and extracts readable text without executing scripts.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import warnings
from dataclasses import dataclass, field
from functools import lru_cache
from html.parser import HTMLParser
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from io import BytesIO
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.core.config import Settings
from app.core.http import OutboundHTTP

logger = logging.getLogger(__name__)


@lru_cache(maxsize=16)
def _package_version(name: str) -> str | None:
    try:
        return package_version(name)
    except PackageNotFoundError:  # pragma: no cover - declared dependency
        return None


class UrlSafetyError(ValueError):
    pass


class UrlFetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class FetchedDocument:
    url: str
    text: str
    title: str | None
    content_type: str
    size_bytes: int
    raw_bytes: bytes | None = None
    extraction: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ExtractedContent:
    """Parsed text plus bounded provenance about the parser that produced it."""

    text: str
    title: str | None
    extraction: dict[str, Any]


def validate_public_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise UrlSafetyError("Only http and https URLs are accepted.")
    if not parsed.hostname:
        raise UrlSafetyError("The URL has no hostname.")
    if parsed.username or parsed.password:
        raise UrlSafetyError("Credentials in a URL are not accepted.")
    host = parsed.hostname.lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise UrlSafetyError("Local hostnames are not accepted.")
    if host in {"metadata.google.internal", "metadata.google.com"}:
        raise UrlSafetyError("Cloud metadata hosts are not accepted.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    try:
        literal = ipaddress.ip_address(host)
        addresses = [literal]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise UrlSafetyError("The hostname could not be resolved.") from exc
        for info in infos:
            try:
                addresses.append(ipaddress.ip_address(info[4][0]))
            except ValueError:
                continue
    if not addresses:
        raise UrlSafetyError("The hostname has no IP address.")
    for address in addresses:
        if not address.is_global:
            raise UrlSafetyError("The URL resolves to a non-public address.")


async def fetch_readable(
    url: str,
    settings: Settings,
    *,
    user_id: str | None = None,
    request_id: str | None = None,
    api_key_id: str | None = None,
) -> FetchedDocument:
    await asyncio.to_thread(validate_public_url, url)
    current = url
    http = OutboundHTTP(timeout=settings.url_fetch_timeout_seconds, retries=0)
    for _ in range(4):
        try:
            response = await http.request(
                "GET",
                current,
                headers={"User-Agent": "FactSpreader/0.1 (+https://fact-spreader.org)"},
            )
        except httpx.HTTPError as exc:
            raise UrlFetchError(f"The URL could not be fetched: {type(exc).__name__}.") from exc
        if response.is_redirect:
            location = response.headers.get("Location")
            if not location:
                raise UrlFetchError("The URL redirected without a location.")
            current = urljoin(current, location)
            await asyncio.to_thread(validate_public_url, current)
            continue
        if response.status_code >= 400:
            raise UrlFetchError(f"The URL returned HTTP {response.status_code}.")
        if len(response.content) > settings.url_fetch_max_bytes:
            raise UrlFetchError("The URL response is too large.")
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        effective_type = sniff_media_type(response.content, content_type)
        parsed = _extract_full(response.content, effective_type, settings)
        if effective_type == "application/pdf" and (
            settings.pdf_ocr_enabled and settings.vision_enabled
        ):
            parsed = await _add_pdf_ocr(
                response.content,
                parsed,
                settings=settings,
                user_id=user_id,
                request_id=request_id,
                api_key_id=api_key_id,
            )
        if not parsed.text.strip():
            raise UrlFetchError("The URL produced no readable text.")
        return FetchedDocument(
            url=current,
            text=parsed.text.strip(),
            title=parsed.title,
            content_type=effective_type,
            size_bytes=len(response.content),
            raw_bytes=response.content,
            extraction=parsed.extraction,
        )
    raise UrlFetchError("The URL redirected too many times.")


async def _add_pdf_ocr(
    data: bytes,
    parsed: ExtractedContent,
    *,
    settings: Settings,
    user_id: str | None,
    request_id: str | None,
    api_key_id: str | None = None,
) -> ExtractedContent:
    """Append OCR text for textless pages; a failed OCR leaves the parse unchanged."""
    from app.services.pdf_ocr import merge_ocr_extraction, ocr_scanned_pdf

    try:
        ocr = await ocr_scanned_pdf(
            data,
            settings=settings,
            user_id=user_id,
            request_id=request_id,
            api_key_id=api_key_id,
        )
    except Exception as exc:  # OCR is best-effort; the original parse still stands
        logger.warning("url_pdf_ocr_failed error=%s", type(exc).__name__)
        return parsed
    if not ocr.pages:
        return parsed
    return ExtractedContent(
        text="\n\n".join(part for part in [parsed.text, ocr.text] if part.strip()),
        title=parsed.title,
        extraction=merge_ocr_extraction(parsed.extraction, ocr),
    )


def _normalise_media_type(value: str | None) -> str:
    return (value or "").split(";", 1)[0].strip().lower()


def _image_media_type(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _looks_like_pdf(data: bytes) -> bool:
    # The PDF header may follow a byte-order mark or a small amount of junk.
    return b"%PDF-" in data[:1024]


def _looks_like_html(data: bytes) -> bool:
    head = data[:1024].lstrip(b"\xef\xbb\xbf\x00\t\n\r ")
    lowered = head.lower()
    return (
        lowered.startswith((b"<!doctype html", b"<html", b"<head", b"<body", b"<article", b"<main"))
        or b"<html" in lowered
    )


def sniff_media_type(data: bytes, declared: str | None = None) -> str:
    """Return the effective media type, preferring content signatures over headers.

    Servers routinely serve PDFs as ``application/octet-stream`` or HTML as
    ``text/plain``. Trusting the header there sends binary data through the text decoder
    and stores binary garbage as document content. Magic bytes are cheap and decisive for
    the formats this reader supports; the declared type remains the fallback.
    """
    normalized = _normalise_media_type(declared)
    if _looks_like_pdf(data):
        return "application/pdf"
    image = _image_media_type(data)
    if image is not None:
        return image
    if _looks_like_html(data):
        return "text/html"
    if normalized == "application/xhtml+xml":
        return "text/html"
    return normalized or "application/octet-stream"


def read_file_bytes(
    *, filename: str, content_type: str, data: bytes, settings: Settings
) -> tuple[str, str | None]:
    """Parse an uploaded check file. The file is subject matter, never a corpus document."""
    parsed = read_file_bytes_with_meta(
        filename=filename, content_type=content_type, data=data, settings=settings
    )
    return parsed.text, parsed.title


def read_file_bytes_with_meta(
    *, filename: str, content_type: str, data: bytes, settings: Settings
) -> ExtractedContent:
    """Parse an uploaded file and return the parser provenance for document storage."""
    if len(data) > settings.upload_max_bytes:
        raise UrlFetchError("The uploaded file is too large.")
    media = _normalise_media_type(content_type)
    effective = sniff_media_type(data, media)
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    # Magic bytes win over a user-supplied name or content type.
    if effective.startswith("image/") or media.startswith("image/"):
        raise UrlFetchError("Image uploads need the vision path, which is not wired yet.")
    if suffix in {"png", "jpg", "jpeg", "webp", "gif"}:
        raise UrlFetchError("Image uploads need the vision path, which is not wired yet.")
    if effective == "application/pdf":
        return _extract_pdf_full(data)
    if effective == "text/html":
        return _extract_html_full(data, settings)
    if media in {"application/pdf", "application/x-pdf"} or suffix == "pdf":
        return _extract_pdf_full(data)
    if suffix in {"html", "htm"}:
        return _extract_html_full(data, settings)
    if (
        media in {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
        or suffix == "docx"
    ):
        return ExtractedContent(
            text=_extract_docx(data),
            title=None,
            extraction={"engine": "python-docx", "version": _package_version("python-docx")},
        )
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            return ExtractedContent(
                text=data.decode(encoding),
                title=None,
                extraction={"engine": "text"},
            )
        except UnicodeDecodeError:
            continue
    return ExtractedContent(
        text=data.decode("utf-8", errors="replace"),
        title=None,
        extraction={"engine": "text"},
    )


def _extract_docx(content: bytes) -> str:
    try:
        from docx import Document as DocxDocument
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise UrlFetchError("DOCX support is not installed.") from exc
    try:
        document = DocxDocument(BytesIO(content))
    except Exception as exc:
        raise UrlFetchError("The DOCX could not be parsed.") from exc
    blocks = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            blocks.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n\n".join(blocks)


def _extract(
    content: bytes, content_type: str, settings: Settings | None = None
) -> tuple[str, str | None]:
    parsed = _extract_full(content, content_type, settings)
    return parsed.text, parsed.title


def _extract_full(
    content: bytes, content_type: str, settings: Settings | None = None
) -> ExtractedContent:
    effective = sniff_media_type(content, content_type)
    if effective == "application/pdf":
        return _extract_pdf_full(content)
    if effective == "text/html" or effective.endswith("+html"):
        return _extract_html_full(content, settings)
    if effective.startswith("image/"):
        raise UrlFetchError("The URL points to an image, which is not supported.")
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            return ExtractedContent(
                text=content.decode(encoding),
                title=None,
                extraction={"engine": "text"},
            )
        except UnicodeDecodeError:
            continue
    return ExtractedContent(
        text=content.decode("utf-8", errors="replace"),
        title=None,
        extraction={"engine": "text"},
    )


def _extract_pdf(content: bytes) -> str:
    return _extract_pdf_full(content).text


def _extract_pdf_full(content: bytes) -> ExtractedContent:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise UrlFetchError("PDF support is not installed.") from exc
    try:
        reader = PdfReader(BytesIO(content))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise UrlFetchError("The PDF could not be parsed.") from exc
    return ExtractedContent(
        text="\n\n".join(page for page in pages if page.strip()),
        title=None,
        extraction={"engine": "pypdf", "version": _package_version("pypdf")},
    )


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered in {"script", "style", "noscript", "template", "svg"}:
            self._skip_depth += 1
        elif lowered == "title":
            self._in_title = True
        elif lowered in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "section"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered in {"script", "style", "noscript", "template", "svg"} and self._skip_depth:
            self._skip_depth -= 1
        elif lowered == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        else:
            self.parts.append(cleaned)
            self.parts.append(" ")

    def text(self) -> str:
        joined = "".join(self.parts)
        lines = [" ".join(line.split()) for line in joined.splitlines()]
        return "\n".join(line for line in lines if line)


def _markdown_table(rows: list[list[str]]) -> str | None:
    cleaned = [
        [" ".join(cell.split()).replace("|", "\\|") for cell in row]
        for row in rows
        if any(cell.strip() for cell in row)
    ]
    if not cleaned:
        return None
    width = max(len(row) for row in cleaned)
    padded = [row + [""] * (width - len(row)) for row in cleaned]
    lines = ["| " + " | ".join(padded[0]) + " |"]
    lines.append("| " + " | ".join(["---"] * width) + " |")
    for row in padded[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _html_tables(decoded: str) -> tuple[str, list[str]]:
    """Replace HTML tables with Markdown blocks and return the remaining HTML."""
    try:
        from lxml import etree  # type: ignore[import-untyped]
        from lxml import html as lxml_html
    except ImportError:  # pragma: no cover - pinned dependency
        return decoded, []
    try:
        tree = lxml_html.fromstring(decoded)
    except (ValueError, etree.ParserError):
        return decoded, []
    tables: list[str] = []
    for table in tree.xpath("//table"):
        rows: list[list[str]] = []
        for row in table.xpath(".//tr"):
            cells = row.xpath("./th|./td")
            if cells:
                rows.append([cell.text_content() for cell in cells])
        markdown = _markdown_table(rows)
        if markdown:
            tables.append(markdown)
        parent = table.getparent()
        if parent is not None:
            parent.remove(table)
    return etree.tostring(tree, encoding="unicode", method="html"), tables


def _decode_html(content: bytes) -> str:
    for encoding in ("utf-8", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def _html_parts(content: bytes) -> tuple[str, str | None, list[str]]:
    decoded = _decode_html(content)
    cleaned, tables = _html_tables(decoded)
    parser = _TextExtractor()
    parser.feed(cleaned)
    title = " ".join(" ".join(parser.title_parts).split()) or None
    return parser.text(), title, tables


_BOILERPLATE_ANCESTORS = (
    "nav",
    "aside",
    "footer",
    "header",
)
_BOILERPLATE_CLASS_HINTS = (
    "related",
    "share",
    "cookie",
    "newsletter",
    "subscribe",
    "social",
    "breadcrumb",
    "sidebar",
    "recommended",
    "teaser",
    "more-topics",
)


def _article_blocks(content: bytes) -> list[str]:
    """Return readable article blocks for recovering content Trafilatura dropped."""
    try:
        from lxml import etree
        from lxml import html as lxml_html
    except ImportError:  # pragma: no cover - pinned dependency
        return []
    try:
        tree = lxml_html.fromstring(content)
    except (ValueError, etree.ParserError):
        return []
    nodes = tree.xpath("//article") or tree.xpath("//main")
    if not nodes:
        return []
    article = max(nodes, key=lambda node: len(node.text_content()))
    blocks: list[str] = []
    seen: set[str] = set()
    # Lists and headings are usually retained by Trafilatura; related-link lists are the
    # main false positive when recovering dropped blocks. Limit recovery to prose blocks.
    for element in article.xpath(".//p|.//figcaption|.//blockquote"):
        if any(element.xpath(f"ancestor::{tag}") for tag in _BOILERPLATE_ANCESTORS):
            continue
        classes = " ".join(
            filter(
                None,
                [
                    element.get("class", ""),
                    element.getparent().get("class", "") if element.getparent() is not None else "",
                ],
            )
        ).casefold()
        if any(hint in classes for hint in _BOILERPLATE_CLASS_HINTS):
            continue
        block = " ".join(element.text_content().split())
        if len(block) < 40 or block in seen:
            continue
        seen.add(block)
        blocks.append(block)
    return blocks


def _block_is_present(block: str, candidate: str) -> bool:
    words = re.findall(r"[a-zäöüß0-9]{5,}", block.casefold())
    if not words:
        return True
    actual = candidate.casefold()
    return sum(word in actual for word in words) / len(words) >= 0.8


def _recover_article_blocks(candidate: str, content: bytes) -> tuple[str, int]:
    missing: list[str] = []
    for block in _article_blocks(content):
        if not _block_is_present(block, candidate):
            missing.append(block)
    if not missing:
        return candidate, 0
    return candidate + "\n\n" + "\n\n".join(missing), len(missing)


def _main_content_markdown(content: bytes) -> str | None:
    """Return Trafilatura's main article as Markdown, or None if it cannot extract one."""
    try:
        # Trafilatura's package initializer imports its optional download helpers, which
        # warn about missing SOCKS support. We only use local extraction, so suppress that
        # unrelated warning rather than adding a SOCKS runtime dependency.
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="SOCKS support.*")
            from trafilatura.core import extract as extract_main_content
    except ImportError:  # pragma: no cover - declared runtime dependency
        return None
    try:
        return extract_main_content(
            _decode_html(content),
            output_format="markdown",
            include_tables=True,
            include_links=False,
            include_images=False,
            url=None,
        )
    except Exception:  # pragma: no cover - defensive around third-party parsing
        return None


def _extract_html(content: bytes, settings: Settings | None = None) -> tuple[str, str | None]:
    parsed = _extract_html_full(content, settings)
    return parsed.text, parsed.title


def _extract_html_full(content: bytes, settings: Settings | None = None) -> ExtractedContent:
    text, title, tables = _html_parts(content)
    enabled = settings is not None and settings.html_main_content_enabled
    if enabled:
        candidate = _main_content_markdown(content)
        reason = "unavailable"
        if candidate is not None:
            candidate = candidate.strip()
            # A candidate that drops most of the page is treated as a failed extraction;
            # boilerplate-only pages legitimately fall back to the legacy text.
            minimum = max(80, int(len(text) * 0.2))
            if len(candidate) >= minimum:
                candidate, recovered = _recover_article_blocks(candidate, content)
                appended = 0
                for table in tables:
                    header = table.splitlines()[0] if table.splitlines() else ""
                    if header and header not in candidate:
                        candidate += "\n\n" + table
                        appended += 1
                return ExtractedContent(
                    text=candidate,
                    title=title,
                    extraction={
                        "engine": "trafilatura",
                        "version": _package_version("trafilatura"),
                        "fallback": False,
                        "main_content_flag": True,
                        "recovered_blocks": recovered,
                        "tables": len(tables),
                        "tables_appended": appended,
                    },
                )
            reason = "candidate_too_short"
    else:
        reason = "flag_disabled"
    if tables:
        text += "\n\n" + "\n\n".join(tables)
    return ExtractedContent(
        text=text,
        title=title,
        extraction={
            "engine": "legacy_html",
            "fallback": enabled,
            "main_content_flag": enabled,
            "reason": reason,
            "tables": len(tables),
        },
    )
