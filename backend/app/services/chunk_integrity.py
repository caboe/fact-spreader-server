"""Verify a retrieved LightRAG chunk against the approved document version (H2).

Checks, research and raw retrieval all turn a retrieved chunk into a document or evidence
record. The chunk comes from a service that used to be reachable without authentication
and whose content is not trusted: the reference in ``file_path`` is only a claim. A chunk
is accepted only when the reference parses exactly, it points at the *current* approved
version (same version number and content hash), the chunk is more than a token fragment,
and its normalised text occurs verbatim in that version's Markdown.

The check is shared so /v1/search and /v1/retrieval apply the same rule as the check
pipeline (retest H2).
"""

from __future__ import annotations

from app.db.models import Document, DocumentVersion

# A single word or two sounds like a fragment that any document could contain; a real
# LightRAG chunk is a paragraph. The bound keeps a forged short chunk from matching a
# common phrase in an approved document.
MIN_CHUNK_CHARS = 12
MIN_CHUNK_WORDS = 2


def normalise_text(value: str) -> str:
    return " ".join(value.split()).casefold()


def chunk_matches_version(content: str, document: Document, version: DocumentVersion) -> bool:
    """True when ``content`` is a verbatim part of the current approved version."""
    if document.deleted or document.state not in {"approved", "indexed"}:
        return False
    if version.version != document.version or version.content_hash != document.content_hash:
        return False
    normalised = normalise_text(content)
    if len(normalised) < MIN_CHUNK_CHARS or len(normalised.split()) < MIN_CHUNK_WORDS:
        return False
    return normalised in normalise_text(version.content_md)
