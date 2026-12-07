"""Resolve our LightRAG ``file_source`` values back to an approved document version.

LightRAG stores the source we give it as ``<document_id>@v<version>``.  A retrieval
response can contain chunks, entities and relationships from an older source while an
asynchronous deletion is still running, so every caller must resolve the source against
the application database before exposing it.
"""

from __future__ import annotations

import re

_SOURCE_RE = re.compile(r"(doc_[A-Za-z0-9]+)@v(\d+)")


def parse_source(file_path: str | None) -> tuple[str, int] | None:
    """Parse exactly one source reference.

    ``fullmatch`` is deliberate: a chunk that carries ``xdoc_…`` or a crafted
    ``doc_…@v1<stuff>`` must not be attributed to an approved document (finding H2). Callers
    that receive LightRAG's ``<SEP>``-joined list split it and parse each part.
    """
    if not file_path:
        return None
    match = _SOURCE_RE.fullmatch(file_path.strip())
    if match is None:
        return None
    return match.group(1), int(match.group(2))


def parse_sources(file_path: str | None) -> list[tuple[str, int]]:
    """Parse all source references in a LightRAG ``file_path`` value."""
    if not file_path:
        return []
    parsed: list[tuple[str, int]] = []
    for part in file_path.split("<SEP>"):
        source = parse_source(part)
        if source is not None and source not in parsed:
            parsed.append(source)
    return parsed
