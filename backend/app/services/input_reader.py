"""SSRF-guarded URL reader for check inputs (AGENTS.md invariant 14, PURPOSE §3.1).

A URL submitted for checking is subject matter, never a corpus document. The guard resolves
the host exactly once, rejects non-public addresses and private DNS answers, and connects to
the checked address with the public ``Host`` header and TLS SNI. That closes the check-then-use
gap (DNS rebinding) and the IDNA 2003/2008 encoding gap that a second resolution in httpx
would open. Redirect targets are checked and pinned the same way. The body is capped and
extracted without executing scripts.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import warnings
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from html.parser import HTMLParser
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from io import BytesIO
from typing import Any
from urllib.parse import SplitResult, urljoin, urlsplit, urlunsplit

import httpx

from app.core.config import Settings
from app.core.http import (
    CircuitOpenError,
    InvalidCompressedResponse,
    OutboundHTTP,
    ResponseTooLargeError,
    UnsupportedContentEncoding,
)

logger = logging.getLogger(__name__)

Resolver = Callable[..., Awaitable[list[tuple[Any, ...]]]]

_USER_AGENT = "FactSpreader/0.1 (+https://fact-spreader.org)"
# A DOI link can legitimately cross several hosts (DOI resolver, publisher, identity
# provider) before the article. Keep the loop bounded, but leave room for that chain.
_MAX_URL_REDIRECTS = 8
_LOCAL_HOSTNAMES = frozenset({"localhost", "localhost.localdomain"})
_METADATA_HOSTNAMES = frozenset({"metadata.google.internal", "metadata.google.com"})
# Instance metadata endpoints are link-local and already refused by the is_global check;
# naming them keeps the refusal explicit for the audit trail.
_METADATA_ADDRESSES = frozenset({"169.254.169.254", "fd00:ec2::254", "100.100.100.200"})
_HOSTNAME_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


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


def _check_hostname_encoding(host: str) -> None:
    """Refuse a host whose literal and IDNA-encoded forms could name different hosts.

    Python's ``idna`` codec is IDNA 2003, while httpx encodes URL hosts with IDNA 2008. For
    ``straße.attacker.example`` an IDNA-2003 guard resolves the public
    ``strasse.attacker.example``, while httpx connects to ``xn--strae-oqa.attacker.example``.
    Refusing every non-ASCII name, and every ASCII name the codec would rewrite, removes that
    ambiguity instead of trying to keep two encoders in sync.
    """
    if not host.isascii():
        raise UrlSafetyError("Internationalised hostnames are not accepted.")
    try:
        encoded = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise UrlSafetyError("The hostname is not a valid DNS name.") from exc
    if encoded != host:
        raise UrlSafetyError("The hostname changes under IDNA encoding.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return
    labels = host[:-1].split(".") if host.endswith(".") else host.split(".")
    if not labels or any(_HOSTNAME_LABEL.fullmatch(label) is None for label in labels):
        raise UrlSafetyError("The hostname is not a valid DNS name.")


def _split_checked_url(url: str) -> tuple[SplitResult, str, int]:
    """Parse a URL and apply the scheme, host and port rules shared by every fetch."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"}:
        raise UrlSafetyError("Only http and https URLs are accepted.")
    if not parsed.hostname:
        raise UrlSafetyError("The URL has no hostname.")
    if parsed.username or parsed.password:
        raise UrlSafetyError("Credentials in a URL are not accepted.")
    host = parsed.hostname.lower()
    if host in _LOCAL_HOSTNAMES or host.endswith(".local"):
        raise UrlSafetyError("Local hostnames are not accepted.")
    if host in _METADATA_HOSTNAMES:
        raise UrlSafetyError("Cloud metadata hosts are not accepted.")
    _check_hostname_encoding(host)
    try:
        port = parsed.port
    except ValueError as exc:
        raise UrlSafetyError("The URL has an invalid port.") from exc
    return parsed, host, port or (443 if parsed.scheme == "https" else 80)


# IPv6 ranges whose payload is an IPv4 address. On a NAT64/6to4 network they can encode
# loopback or a metadata address that the raw address check would not see (retest H1
# residual).
_EMBEDDED_V4_NETWORKS = tuple(
    ipaddress.ip_network(cidr) for cidr in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "::/96")
)


def _refuse_non_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
    """Refuse one resolved address; IPv4-mapped IPv6 answers are judged as IPv4."""
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        _refuse_non_public(address.ipv4_mapped)
        return
    if isinstance(address, ipaddress.IPv6Address) and any(
        address in network for network in _EMBEDDED_V4_NETWORKS
    ):
        raise UrlSafetyError("The URL resolves to an IPv4-embedding IPv6 address.")
    if str(address) in _METADATA_ADDRESSES or address.is_link_local:
        raise UrlSafetyError("The URL resolves to a link-local or metadata address.")
    if not address.is_global:
        raise UrlSafetyError("The URL resolves to a non-public address.")


def _check_public_addresses(addresses: Sequence[str]) -> None:
    """Require every resolved address to be public; a partially public answer is refused."""
    if not addresses:
        raise UrlSafetyError("The hostname has no IP address.")
    for raw in addresses:
        try:
            address = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise UrlSafetyError("The hostname has no IP address.") from exc
        _refuse_non_public(address)


def _addresses_from_infos(infos: Sequence[tuple[Any, ...]]) -> list[str]:
    addresses: list[str] = []
    for info in infos:
        if len(info) < 5:
            continue
        sockaddr = info[4]
        if not isinstance(sockaddr, tuple) or not sockaddr:
            continue
        address = str(sockaddr[0])
        try:
            ipaddress.ip_address(address)
        except ValueError:
            continue
        if address not in addresses:
            addresses.append(address)
    return addresses


def validate_public_url(url: str) -> None:
    """Refuse a URL whose host is not a public, unambiguously encoded name.

    This synchronous guard answers "is this URL allowed?" for callers that only need the
    verdict. Fetching uses :func:`_prepare_target`, which returns the checked address so the
    connection cannot be steered to a second DNS answer.
    """
    _parsed, host, port = _split_checked_url(url)
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise UrlSafetyError("The hostname could not be resolved.") from exc
        addresses = _addresses_from_infos(infos)
    else:
        addresses = [str(literal)]
    _check_public_addresses(addresses)


async def _system_resolver(*args: Any, **kwargs: Any) -> list[tuple[Any, ...]]:
    return await asyncio.get_running_loop().getaddrinfo(*args, **kwargs)


async def _resolve_public_addresses(host: str, port: int, resolver: Resolver | None) -> list[str]:
    resolve = resolver or _system_resolver
    try:
        infos = await resolve(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise UrlSafetyError("The hostname could not be resolved.") from exc
    addresses = _addresses_from_infos(infos)
    _check_public_addresses(addresses)
    return addresses


def _preferred_address(addresses: Sequence[str]) -> str:
    # Every answer is public, so any of them is safe; prefer IPv4 for reachability.
    for candidate in addresses:
        if ipaddress.ip_address(candidate).version == 4:
            return candidate
    return addresses[0]


async def _prepare_target(
    url: str, *, resolver: Resolver | None
) -> tuple[str, dict[str, str], dict[str, Any]]:
    """Resolve ``url`` once and return the pinned request URL, headers and extensions.

    The returned URL uses the validated IP, while ``Host`` and ``sni_hostname`` keep the
    public name, so httpx never resolves the hostname again between the check and the
    connection. Every address in the answer is validated before one is chosen.
    """
    parsed, host, port = _split_checked_url(url)
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        addresses = await _resolve_public_addresses(host, port, resolver)
        address = _preferred_address(addresses)
    else:
        _check_public_addresses([str(literal)])
        address = str(literal)
    netloc = f"[{address}]" if ":" in address else address
    if parsed.port is not None:
        netloc = f"{netloc}:{parsed.port}"
    send_url = urlunsplit((parsed.scheme, netloc, parsed.path or "/", parsed.query, ""))
    authority_host = f"[{host}]" if ":" in host else host
    authority = authority_host if parsed.port is None else f"{authority_host}:{parsed.port}"
    headers = {"Host": authority}
    extensions: dict[str, Any] = {"sni_hostname": host} if parsed.scheme == "https" else {}
    return send_url, headers, extensions


async def fetch_readable(
    url: str,
    settings: Settings,
    *,
    user_id: str | None = None,
    request_id: str | None = None,
    api_key_id: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: Resolver | None = None,
) -> FetchedDocument:
    """Fetch and extract readable text, re-validating and re-pinning every redirect.

    ``transport`` and ``resolver`` are injection points for the tests; production callers
    leave both unset. Each attempt resolves the host once through :func:`_prepare_target` and
    connects to that address, so no second lookup can differ from the checked one.
    """
    current = url
    http = OutboundHTTP(timeout=settings.url_fetch_timeout_seconds, retries=0, transport=transport)
    for _ in range(_MAX_URL_REDIRECTS + 1):
        send_url, pinned_headers, extensions = await _prepare_target(current, resolver=resolver)
        try:
            # Stream and cap: the cap counts decoded bytes, so a gzip bomb is aborted while
            # it expands instead of being read into memory in full (finding H5).
            status, response_headers, content = await http.request_capped(
                "GET",
                send_url,
                max_bytes=settings.url_fetch_max_bytes,
                headers={"User-Agent": _USER_AGENT, **pinned_headers},
                extensions=extensions,
                breaker_key=urlsplit(current).hostname or current,
            )
        except ResponseTooLargeError as exc:
            raise UrlFetchError("The URL response is too large.") from exc
        except UnsupportedContentEncoding as exc:
            raise UrlFetchError("The URL uses an unsupported content encoding.") from exc
        except InvalidCompressedResponse as exc:
            raise UrlFetchError("The URL response could not be decompressed.") from exc
        except CircuitOpenError as exc:
            # A broken site must not surface as a 500 for the whole check.
            raise UrlFetchError("The URL is temporarily unavailable.") from exc
        except httpx.InvalidURL as exc:
            raise UrlFetchError("The URL is invalid.") from exc
        except httpx.HTTPError as exc:
            raise UrlFetchError(f"The URL could not be fetched: {type(exc).__name__}.") from exc
        if status in {301, 302, 303, 307, 308}:
            location = response_headers.get("location")
            if not location:
                raise UrlFetchError("The URL redirected without a location.")
            current = urljoin(current, location)
            continue
        if status >= 400:
            if status == 403:
                raise UrlFetchError(
                    "The URL returned HTTP 403. The site may refuse automated access; "
                    "download the document in a browser and upload the file instead."
                )
            raise UrlFetchError(f"The URL returned HTTP {status}.")
        # Science.org answers cookie-less clients with a 200 site-navigation page at
        # /action/cookieAbsent. Its text is not the article, so it must not become a
        # ready document merely because the status is 200.
        if "cookieabsent" in current.lower():
            raise UrlFetchError(
                "The site requires a browser cookie before it serves the document. "
                "Download it in a browser and upload the file instead."
            )
        content_type = response_headers.get("content-type", "").split(";", 1)[0].strip().lower()
        effective_type = sniff_media_type(content, content_type)
        parsed = _extract_full(content, effective_type, settings)
        if effective_type == "application/pdf" and (
            settings.pdf_ocr_enabled and settings.vision_enabled
        ):
            parsed = await _add_pdf_ocr(
                content,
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
            size_bytes=len(content),
            raw_bytes=content,
            extraction=parsed.extraction,
        )
    raise UrlFetchError(f"The URL redirected more than {_MAX_URL_REDIRECTS} times.")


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
        return _extract_pdf_full(data, settings)
    if effective == "text/html":
        return _extract_html_full(data, settings)
    if media in {"application/pdf", "application/x-pdf"} or suffix == "pdf":
        return _extract_pdf_full(data, settings)
    if suffix in {"html", "htm"}:
        return _extract_html_full(data, settings)
    if (
        media in {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
        or suffix == "docx"
    ):
        return ExtractedContent(
            text=_extract_docx(data, settings),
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


def _check_zip_bomb(content: bytes, settings: Settings | None) -> None:
    """Refuse a ZIP container whose real expansion is implausible (retest H5d).

    The central directory's declared sizes are attacker-controlled, so the guard reads
    each member through ``archive.open`` with a hard cap and counts the bytes that are
    actually produced. A member is never materialised beyond the remaining budget.
    """
    if settings is None:
        return
    import zipfile

    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            uncompressed = 0
            for info in archive.infolist():
                if info.is_dir():
                    continue
                compressed_entry = max(1, info.compress_size)
                if info.file_size > compressed_entry * settings.zip_max_compression_ratio:
                    raise UrlFetchError("The DOCX has an implausible compression ratio.")
                with archive.open(info) as member:
                    while True:
                        chunk = member.read(64 * 1024)
                        if not chunk:
                            break
                        uncompressed += len(chunk)
                        if uncompressed > settings.docx_max_uncompressed_bytes:
                            raise UrlFetchError("The DOCX expands to too much data.")
            if uncompressed > max(1, len(content)) * settings.zip_max_compression_ratio:
                raise UrlFetchError("The DOCX has an implausible compression ratio.")
    except UrlFetchError:
        raise
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError) as exc:
        raise UrlFetchError("The DOCX could not be parsed.") from exc


def _extract_docx(content: bytes, settings: Settings | None = None) -> str:
    _check_zip_bomb(content, settings)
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
        return _extract_pdf_full(content, settings)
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


def _extract_pdf_full(content: bytes, settings: Settings | None = None) -> ExtractedContent:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise UrlFetchError("PDF support is not installed.") from exc
    # A page cap bounds the synchronous parser before it walks an attacker-sized document
    # (finding H5).
    max_pages = settings.pdf_max_pages if settings is not None else 200
    try:
        reader = PdfReader(BytesIO(content))
        if len(reader.pages) > max_pages:
            raise UrlFetchError("The PDF has too many pages.")
        pages = [page.extract_text() or "" for page in reader.pages]
    except UrlFetchError:
        raise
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
