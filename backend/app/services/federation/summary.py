"""Generated federation summaries (PROTOCOL §17.7, D104).

A summary is our description of a document, never a quotation: at most 150 words, at most
25 % of the document's words, no quotation mark and no verbatim span longer than 25
characters. It is generated through the gateway by the optional ``fs-summary`` role and
cached per document version, language and model. A missing role, a gateway failure or two
failed consistency checks omit the summary; they never block the document export.
"""

from __future__ import annotations

import logging
import re

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import DocumentWarning, FederationSummary
from app.core.config import Settings
from app.core.ids import new_id, utcnow
from app.db.models import Document, DocumentVersion, FederationSummaryCache, ModelRecord, Provider
from app.llm.aliases import FS_SUMMARY
from app.llm.client import LLMClient, LLMError, TextLLM

logger = logging.getLogger(__name__)

MAX_SUMMARY_WORDS = 150
MAX_SUMMARY_RATIO = 0.25
MAX_VERBATIM_CHARS = 25
# A window of 26 characters proves a common span longer than 25.
_VERBATIM_WINDOW = MAX_VERBATIM_CHARS + 1
_QUOTATION_MARKS = frozenset('"“”„«»')
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
_LANGUAGE_NAMES = {"en": "English", "de": "German", "fr": "French", "es": "Spanish"}


def summary_language(document_language: str, supported: list[str]) -> str:
    return document_language if document_language in supported else "en"


def word_cap(document_text: str) -> int:
    words = len(document_text.split())
    return min(MAX_SUMMARY_WORDS, int(words * MAX_SUMMARY_RATIO))


def _word_count(text: str) -> int:
    return len(text.split())


def has_quotation_marks(text: str) -> bool:
    return any(character in _QUOTATION_MARKS for character in text)


def verbatim_overlap(summary: str, source: str) -> bool:
    """True when the summary shares a span longer than 25 characters with the source."""
    normalized_summary = " ".join(summary.split())
    normalized_source = " ".join(source.split())
    if len(normalized_summary) < _VERBATIM_WINDOW:
        return False
    return any(
        normalized_summary[index : index + _VERBATIM_WINDOW] in normalized_source
        for index in range(len(normalized_summary) - _VERBATIM_WINDOW + 1)
    )


def trim_to_words(text: str, cap: int) -> str:
    """Cut an over-long summary at the last sentence boundary inside the cap, else by word."""
    sentences = _SENTENCE_BREAK.split(text.strip())
    kept: list[str] = []
    for sentence in sentences:
        if _word_count(" ".join([*kept, sentence])) > cap:
            break
        kept.append(sentence)
    if kept:
        return " ".join(kept)
    return " ".join(text.split()[:cap])


def _violations(text: str, source: str, cap: int) -> set[str]:
    violations: set[str] = set()
    if not text.strip():
        violations.add("empty")
    if has_quotation_marks(text):
        violations.add("quotes")
    if _word_count(text) > cap:
        violations.add("too_long")
    if verbatim_overlap(text, source):
        violations.add("verbatim")
    return violations


def _corrective_message(violations: set[str], cap: int) -> str:
    parts = [f"Write at most {cap} words."]
    if "quotes" in violations:
        parts.append("Do not use any quotation marks.")
    if "verbatim" in violations:
        parts.append(
            "Do not copy any span longer than 25 characters from the document; paraphrase."
        )
    if "too_long" in violations:
        parts.append("Your previous attempt was too long.")
    if "empty" in violations:
        parts.append("Return a complete summary, not an empty answer.")
    return " ".join(parts)


async def summary_model(session: AsyncSession) -> ModelRecord | None:
    return (
        await session.execute(
            select(ModelRecord)
            .join(Provider, Provider.id == ModelRecord.provider_id)
            .where(
                ModelRecord.gateway_alias == FS_SUMMARY,
                ModelRecord.enabled.is_(True),
                Provider.enabled.is_(True),
            )
        )
    ).scalar_one_or_none()


async def _read_cache(
    session: AsyncSession, *, document_id: str, version: int, language: str, model_id: str
) -> FederationSummaryCache | None:
    return (
        await session.execute(
            select(FederationSummaryCache).where(
                FederationSummaryCache.document_id == document_id,
                FederationSummaryCache.version == version,
                FederationSummaryCache.language == language,
                FederationSummaryCache.model_id == model_id,
            )
        )
    ).scalar_one_or_none()


def _summary_from_cache(row: FederationSummaryCache) -> FederationSummary:
    return FederationSummary(
        text=row.text, kind="generated_summary", language=row.language, model_id=row.model_id
    )


async def generate_summary(
    session: AsyncSession,
    *,
    document: Document,
    version: DocumentVersion,
    settings: Settings,
    llm: TextLLM | None = None,
) -> tuple[FederationSummary | None, DocumentWarning | None]:
    """Return a checked summary, or ``(None, warning)``; never raises for model trouble."""
    model = await summary_model(session)
    if model is None:
        return None, DocumentWarning(
            code="summary_unavailable",
            message="No federation summary role is configured.",
        )
    language = summary_language(document.language, settings.supported_languages)
    cached = await _read_cache(
        session,
        document_id=document.id,
        version=version.version,
        language=language,
        model_id=model.id,
    )
    if cached is not None:
        return _summary_from_cache(cached), None

    source = version.content_md
    cap = word_cap(source)
    if cap < 5:
        return None, DocumentWarning(
            code="summary_unavailable",
            message="The document is too short for a useful summary.",
        )
    client: TextLLM = llm or LLMClient(settings, consumer="federation_summary")
    messages = [
        {
            "role": "system",
            "content": (
                "You write a neutral description of a document for another fact-checking "
                "instance. Never quote. Never use quotation marks. Do not copy spans: "
                "paraphrase. Write in the requested language."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Language: {_LANGUAGE_NAMES[language]}.\n"
                f"Write a summary of at most {cap} words describing what the document "
                f"covers, its central claims and the kind of evidence it gives.\n\n"
                f"Document:\n{source}"
            ),
        },
    ]
    candidate = ""
    for attempt in range(2):
        try:
            candidate, _usage = await client.chat_text(
                alias=FS_SUMMARY,
                messages=messages,
                data_classes=["own_corpus"],
                purpose="federation_summary",
                max_tokens=min(800, max(120, cap * 4)),
                temperature=0.2,
            )
        except LLMError as exc:
            logger.warning(
                "federation_summary_failed",
                extra={"event": "federation", "document_id": document.id, "code": exc.code},
            )
            return None, DocumentWarning(
                code="summary_unavailable",
                message="The summary model could not be reached.",
            )
        candidate = candidate.strip()
        violations = _violations(candidate, source, cap)
        if not violations:
            return await _store_summary(
                session,
                document_id=document.id,
                version=version.version,
                language=language,
                model_id=model.id,
                text=candidate,
            )
        if attempt == 0:
            messages = [
                *messages,
                {"role": "assistant", "content": candidate},
                {"role": "user", "content": _corrective_message(violations, cap)},
            ]
            continue
        # The second attempt may only overrun the length; trimming keeps the other checks.
        if violations <= {"too_long"}:
            trimmed = trim_to_words(candidate, cap)
            if trimmed and not _violations(trimmed, source, cap):
                return await _store_summary(
                    session,
                    document_id=document.id,
                    version=version.version,
                    language=language,
                    model_id=model.id,
                    text=trimmed,
                )
    return None, DocumentWarning(
        code="summary_consistency_failed",
        message="The generated summary did not pass the consistency checks.",
    )


async def _store_summary(
    session: AsyncSession,
    *,
    document_id: str,
    version: int,
    language: str,
    model_id: str,
    text: str,
) -> tuple[FederationSummary | None, DocumentWarning | None]:
    row = FederationSummaryCache(
        id=new_id("sum"),
        document_id=document_id,
        version=version,
        language=language,
        model_id=model_id,
        text=text,
        created_at=utcnow(),
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        # A concurrent export stored the same key first; use that one.
        await session.rollback()
        existing = await _read_cache(
            session,
            document_id=document_id,
            version=version,
            language=language,
            model_id=model_id,
        )
        if existing is not None:
            return _summary_from_cache(existing), None
        return None, DocumentWarning(
            code="summary_unavailable",
            message="The summary could not be stored.",
        )
    return (
        FederationSummary(
            text=text, kind="generated_summary", language=language, model_id=model_id
        ),
        None,
    )
