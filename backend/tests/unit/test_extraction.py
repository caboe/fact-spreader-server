"""Span location and overlap handling for extraction (PURPOSE §3.1)."""

from __future__ import annotations

import pytest
from app.contracts.api import Scope, Span
from app.contracts.enums import StatementKind, StatementLayer, TemporalMode
from app.pipeline.extraction import (
    ExtractedStatementOut,
    ExtractionOutput,
    LocatedStatement,
    _dedupe_overlaps,
    _locate,
    extract_statements,
)


def statement(start: int, end: int, text: str) -> LocatedStatement:
    return LocatedStatement(
        text=text,
        span=Span(start=start, end=end, text=text),
        kind=StatementKind.FACT,
        checkworthy=True,
        relevance=0.5,
        scope=Scope(),
        topics=[],
        domain_tags=[],
        keywords_high=[],
        keywords_low=[],
    )


def test_exact_span_is_found() -> None:
    text = "The rate is high. It will fall."
    assert _locate(text, "The rate is high.") == (0, 17)


def test_case_and_whitespace_variants_are_located() -> None:
    text = "The  rate\nis high."
    found = _locate(text, "the rate is high.")
    assert found is not None
    assert text[found[0] : found[1]] == text


def test_unlocatable_text_is_rejected() -> None:
    assert _locate("The rate is high.", "A completely different sentence.") is None


def test_overlapping_extractions_keep_the_longer_one() -> None:
    text = "the raw figure is misleading"
    kept = _dedupe_overlaps(
        [
            statement(0, 12, text[0:12]),
            statement(0, len(text), text),
            statement(10, 20, text[10:20]),
        ]
    )
    assert len(kept) == 1
    assert kept[0].span.text == text


class _StubLLM:
    """Minimal structured-LLM stand-in returning a fixed extraction output."""

    def __init__(self, output: ExtractionOutput) -> None:
        self._output = output

    async def chat_structured(self, **_kwargs: object) -> tuple[ExtractionOutput, None]:
        return self._output, None


def _valid_narrative_output() -> ExtractionOutput:
    return ExtractionOutput(
        statements=[
            ExtractedStatementOut(
                text="Germany works the least.",
                kind="implied_conclusion",
                checkworthy=True,
                layer="narrative",
                narrative={
                    "pattern": "composition_effect",
                    "framing_summary": "Frames Germany as the hardest-working-or-least-working "
                    "outlier without separating part-time work.",
                    "missing_context": ["Part-time share in Germany"],
                    "evidence": [],
                },
            )
        ]
    )


async def _extract(output: ExtractionOutput, text: str) -> list[LocatedStatement]:
    result = await extract_statements(
        _StubLLM(output),  # type: ignore[arg-type]
        text=text,
        language="en",
        user_id=None,
        topics=["labor_statistics"],
        domain_tags=["economics"],
    )
    return result.statements


@pytest.mark.asyncio
async def test_a_narrative_statement_is_stored_without_a_checkworthy_core() -> None:
    """Regression test (D-H): a framing statement must not enter the fact pipeline. The
    narrative layer forces checkworthy off; the framing analysis is carried along untouched."""
    located = await _extract(_valid_narrative_output(), "Germany works the least.")
    assert len(located) == 1
    item = located[0]
    assert item.layer is StatementLayer.NARRATIVE
    assert item.checkworthy is False
    assert item.kind is StatementKind.IMPLIED_CONCLUSION
    assert item.narrative is not None
    assert item.narrative.pattern == "composition_effect"
    assert item.narrative.framing_summary.strip() != ""
    assert item.narrative.missing_context == ["Part-time share in Germany"]


@pytest.mark.asyncio
async def test_a_narrative_without_a_framing_summary_is_downgraded_to_a_fact() -> None:
    """Regression test (D-H): extraction must never fabricate framing content (invariant 1).
    A narrative candidate with an empty framing summary falls back to a plain fact so the
    statement stays valid and checkable rather than entering the result half-formed."""
    output = ExtractionOutput(
        statements=[
            ExtractedStatementOut(
                text="Germany works the least.",
                kind="fact",
                checkworthy=True,
                layer="narrative",
                narrative={"pattern": None, "framing_summary": "   "},
            )
        ]
    )
    located = await _extract(output, "Germany works the least.")
    assert len(located) == 1
    item = located[0]
    assert item.layer is StatementLayer.FACT
    assert item.narrative is None
    assert item.checkworthy is True


@pytest.mark.asyncio
async def test_opinion_kind_stays_never_checkworthy_on_the_fact_layer() -> None:
    """The pre-existing kind cap still applies: ``opinion`` on the fact layer never becomes
    checkworthy, so pure evaluative text cannot leak into verification."""
    output = ExtractionOutput(
        statements=[
            ExtractedStatementOut(
                text="That is simply shameful.",
                kind="opinion",
                checkworthy=True,
            )
        ]
    )
    located = await _extract(output, "That is simply shameful.")
    assert located[0].layer is StatementLayer.FACT
    assert located[0].checkworthy is False


@pytest.mark.asyncio
async def test_scope_temporal_mode_defaults_to_current_and_round_trips_timeless() -> None:
    """The temporal mode is additive: old payloads default to current; timeless survives."""
    text = "The climate has always changed."
    default_output = ExtractionOutput(statements=[ExtractedStatementOut(text=text, kind="fact")])
    located = await _extract(default_output, text)
    assert located[0].scope.temporal_mode is TemporalMode.CURRENT

    timeless_output = ExtractionOutput(
        statements=[
            ExtractedStatementOut(text=text, kind="fact", scope={"temporal_mode": "timeless"})
        ]
    )
    located = await _extract(timeless_output, text)
    assert located[0].scope.temporal_mode is TemporalMode.TIMELESS
