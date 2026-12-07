"""URL scheme checks for stored and displayed links (audit finding M13).

A document URL is rendered as a link. It must be an absolute http(s) URL: ``javascript:``,
``file:``, ``data:`` and protocol-relative values are not sources. The check is applied
where the value enters the system (request contract and peer import) and again in the SPA
before a value becomes an ``href``.
"""

from __future__ import annotations

from urllib.parse import urlsplit

_ALLOWED_SCHEMES = frozenset({"http", "https"})


def safe_http_url(value: str | None) -> str | None:
    """Return the URL if it is an absolute http(s) URL, else raise ``ValueError``."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if any(character in text for character in ("\r", "\n", "\t", "\x00")):
        raise ValueError("A URL must not contain control characters.")
    parts = urlsplit(text)
    if parts.scheme.lower() not in _ALLOWED_SCHEMES or not parts.netloc:
        raise ValueError("Only absolute http and https URLs are accepted.")
    return text
