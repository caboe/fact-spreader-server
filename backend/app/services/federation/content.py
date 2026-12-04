"""What text an export may carry (PROTOCOL §17.4, D104).

The sender decides; the receiver may only narrow. An unknown ``redistribution`` value fails
closed to ``metadata_only``. The excerpt is deterministic: the first passage cut at a
paragraph boundary that stays within both the absolute and the relative cap.
"""

from __future__ import annotations

from app.contracts.api import DocumentWarning, FederationContent
from app.core.config import Settings
from app.core.ids import sha256_text
from app.db.models import Document, DocumentVersion

EXCERPT_MAX_CHARS = 1500
EXCERPT_MAX_RATIO = 0.10
SUMMARY_MAX_WORDS = 150
SUMMARY_MAX_RATIO = 0.25
SUMMARY_MAX_VERBATIM_CHARS = 25


def excerpt_cap(document_chars: int) -> int:
    """The excerpt length limit: at most 1,500 characters *and* 10 % of the document."""
    return max(1, min(EXCERPT_MAX_CHARS, int(document_chars * EXCERPT_MAX_RATIO)))


def select_excerpt(markdown: str) -> str:
    """The first passage, cut at a paragraph boundary, inside both caps."""
    cap = excerpt_cap(len(markdown))
    if len(markdown) <= cap:
        return markdown
    window = markdown[:cap]
    boundary = window.rfind("\n\n")
    if boundary <= 0:
        boundary = window.rfind("\n")
    if boundary <= 0:
        boundary = window.rfind(" ")
    if boundary <= 0:
        boundary = cap
    return window[:boundary].rstrip()


def build_content(
    document: Document,
    version: DocumentVersion | None,
    *,
    settings: Settings,
) -> tuple[FederationContent, list[DocumentWarning]]:
    """Return the content block and the bundle warnings for one document."""
    warnings: list[DocumentWarning] = []
    redistribution = document.redistribution or "metadata_only"
    figures_omitted = bool(document.figures)
    if redistribution not in {"metadata_only", "excerpts_only", "full_text"}:
        redistribution = "metadata_only"

    if redistribution == "metadata_only" or version is None:
        return (
            FederationContent(
                mode="metadata_only",
                markdown=None,
                sha256=None,
                truncated=False,
                figures_omitted=figures_omitted,
            ),
            warnings,
        )

    markdown = version.content_md
    if redistribution == "full_text" and (
        len(markdown.encode("utf-8")) <= settings.federation_max_document_bytes
    ):
        content = FederationContent(
            mode="full_text",
            markdown=markdown,
            sha256=sha256_text(markdown),
            truncated=False,
            figures_omitted=figures_omitted,
        )
    else:
        if redistribution == "full_text":
            warnings.append(
                DocumentWarning(
                    code="federation_excerpt_fallback",
                    message=(
                        "The document is larger than the federation size cap; only an "
                        "excerpt is served."
                    ),
                )
            )
        excerpt = select_excerpt(markdown)
        content = FederationContent(
            mode="excerpt",
            markdown=excerpt,
            sha256=sha256_text(excerpt),
            truncated=len(excerpt) < len(markdown),
            figures_omitted=figures_omitted,
        )
    # Phase 1 has no summary role wired into export. A null summary with this warning is
    # the documented "no summary configured" case and never blocks the document.
    warnings.append(
        DocumentWarning(
            code="summary_unavailable",
            message="No generated summary is available for this document.",
        )
    )
    return content, warnings


def export_policy(settings: Settings) -> dict[str, int | float]:
    return {
        "summary_max_words": SUMMARY_MAX_WORDS,
        "summary_max_ratio": SUMMARY_MAX_RATIO,
        "summary_max_verbatim_chars": SUMMARY_MAX_VERBATIM_CHARS,
        "excerpt_max_chars": EXCERPT_MAX_CHARS,
        "excerpt_max_ratio": EXCERPT_MAX_RATIO,
        "max_page_size": settings.federation_page_size_max,
        "rate_limit_per_minute": settings.federation_rate_limit_per_minute,
    }
