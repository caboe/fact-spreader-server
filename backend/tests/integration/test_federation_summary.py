"""Generated federation summaries against a fake model (PROTOCOL §17.7)."""

from __future__ import annotations

from typing import Any

import pytest
from app.core.config import Settings
from app.core.ids import new_id, sha256_text, utcnow
from app.db.models import Document, DocumentVersion, Instance, ModelRecord
from app.llm.client import LLMError, LLMUsage
from app.services.federation.summary import generate_summary
from sqlalchemy import delete, select

pytestmark = [pytest.mark.integration, pytest.mark.federation]

SOURCE = (
    "The city council met on Tuesday and approved spending for roads, schools and parks "
    "after a debate that lasted several hours. The opposition criticised the pace of the "
    "decision and asked for a second vote next month."
)
VERBATIM = "The city council met on Tuesday"
CLEAN = "A report about a local spending decision."


class FakeSummaryLLM:
    def __init__(self, responses: list[str | Exception]) -> None:
        self.responses = list(responses)
        self.calls = 0
        self.messages: list[list[dict[str, str]]] = []

    async def chat_text(
        self,
        *,
        alias: str,
        messages: list[dict[str, str]],
        data_classes: list[str],
        purpose: str,
        user_id: str | None = None,
        max_tokens: int = 1200,
        temperature: float = 0.4,
    ) -> tuple[str, LLMUsage]:
        self.calls += 1
        self.messages.append(messages)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response, LLMUsage(tokens_in=100, tokens_out=20)


async def _document_and_version(
    app: Any, *, language: str = "en", content: str = SOURCE
) -> tuple[Document, DocumentVersion]:
    async with app.state.db.session_factory() as session:
        instance = (await session.execute(select(Instance).limit(1))).scalar_one()
        document_id = new_id("doc")
        document = Document(
            id=document_id,
            title="Local budget report",
            publisher="Test",
            authors=[],
            source_quality="A",
            source_quality_basis={},
            domain_tags=[],
            language=language,
            redistribution="excerpts_only",
            origin_instance_id=instance.id,
            origin_document_id=document_id,
            origin_version=1,
            content_hash=sha256_text(content),
            state="approved",
            version=1,
            warnings=[],
            figures=[],
            deleted=False,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        version = DocumentVersion(
            id=new_id("ver"),
            document_id=document_id,
            version=1,
            content_hash=sha256_text(content),
            content_md=content,
            size_bytes=len(content),
            created_at=utcnow(),
        )
        session.add_all([document, version])
        await session.commit()
        return document, version


async def test_a_clean_summary_is_stored_and_served_from_the_cache(
    app: Any, settings: Settings
) -> None:
    document, version = await _document_and_version(app)
    fake = FakeSummaryLLM([CLEAN])
    async with app.state.db.session_factory() as session:
        summary, warning = await generate_summary(
            session, document=document, version=version, settings=settings, llm=fake
        )
    assert warning is None
    assert summary is not None
    assert summary.text == CLEAN
    assert summary.kind == "generated_summary"
    assert len(summary.text.split()) <= 150
    assert fake.calls == 1

    async with app.state.db.session_factory() as session:
        again, warning_again = await generate_summary(
            session, document=document, version=version, settings=settings, llm=fake
        )
    assert warning_again is None
    assert again is not None and again.text == CLEAN
    assert fake.calls == 1


async def test_a_verbatim_summary_is_regenerated_once_and_then_accepted(
    app: Any, settings: Settings
) -> None:
    document, version = await _document_and_version(app)
    fake = FakeSummaryLLM([VERBATIM, CLEAN])
    async with app.state.db.session_factory() as session:
        summary, warning = await generate_summary(
            session, document=document, version=version, settings=settings, llm=fake
        )
    assert warning is None
    assert summary is not None and summary.text == CLEAN
    assert fake.calls == 2
    assert any("25 characters" in message["content"] for message in fake.messages[1])


async def test_a_second_verbatim_summary_omits_the_summary(app: Any, settings: Settings) -> None:
    document, version = await _document_and_version(app)
    fake = FakeSummaryLLM([VERBATIM, VERBATIM])
    async with app.state.db.session_factory() as session:
        summary, warning = await generate_summary(
            session, document=document, version=version, settings=settings, llm=fake
        )
    assert summary is None
    assert warning is not None
    assert warning.code == "summary_consistency_failed"
    assert fake.calls == 2


async def test_quotation_marks_are_regenerated_and_then_refused(
    app: Any, settings: Settings
) -> None:
    document, version = await _document_and_version(app)
    quoted = 'The report calls the plan "ambitious".'
    fake = FakeSummaryLLM([quoted, quoted])
    async with app.state.db.session_factory() as session:
        summary, warning = await generate_summary(
            session, document=document, version=version, settings=settings, llm=fake
        )
    assert summary is None
    assert warning is not None and warning.code == "summary_consistency_failed"


async def test_an_over_long_second_attempt_is_trimmed_within_the_cap(
    app: Any, settings: Settings
) -> None:
    document, version = await _document_and_version(app)
    too_long = " ".join(f"token{index}" for index in range(60))
    fake = FakeSummaryLLM([too_long, too_long])
    async with app.state.db.session_factory() as session:
        summary, warning = await generate_summary(
            session, document=document, version=version, settings=settings, llm=fake
        )
    assert warning is None
    assert summary is not None
    assert len(summary.text.split()) <= 9  # 25 % of the 37 source words
    assert '"' not in summary.text


async def test_a_missing_summary_role_degrades_without_a_model_call(
    app: Any, settings: Settings
) -> None:
    document, version = await _document_and_version(app)
    async with app.state.db.session_factory() as session:
        await session.execute(delete(ModelRecord).where(ModelRecord.gateway_alias == "fs-summary"))
        await session.commit()
    fake = FakeSummaryLLM([CLEAN])
    async with app.state.db.session_factory() as session:
        summary, warning = await generate_summary(
            session, document=document, version=version, settings=settings, llm=fake
        )
    assert summary is None
    assert warning is not None and warning.code == "summary_unavailable"
    assert fake.calls == 0


async def test_a_model_failure_degrades_instead_of_failing_the_export(
    app: Any, settings: Settings
) -> None:
    document, version = await _document_and_version(app)
    fake = FakeSummaryLLM([LLMError(503, "provider_unavailable", "down")])
    async with app.state.db.session_factory() as session:
        summary, warning = await generate_summary(
            session, document=document, version=version, settings=settings, llm=fake
        )
    assert summary is None
    assert warning is not None and warning.code == "summary_unavailable"


async def test_a_document_in_another_language_uses_english_when_unsupported(
    app: Any, settings: Settings
) -> None:
    document, version = await _document_and_version(app, language="it")
    fake = FakeSummaryLLM([CLEAN])
    async with app.state.db.session_factory() as session:
        summary, warning = await generate_summary(
            session, document=document, version=version, settings=settings, llm=fake
        )
    assert warning is None and summary is not None
    assert summary.language == "en"
