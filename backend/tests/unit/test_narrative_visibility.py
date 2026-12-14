# SPDX-License-Identifier: AGPL-3.0-or-later
"""Result visibility of narrative statements (D-H, PURPOSE §3.1)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.contracts.api import (
    FactCheckResult,
    InputInfo,
    NarrativeAnalysis,
    PipelineInfo,
    Scope,
    Span,
    Statement,
    WhatIsMissing,
)
from app.contracts.enums import StatementKind, StatementLayer, Verdict
from app.pipeline.compact import build_compact
from app.pipeline.gate import overall_verdict
from app.pipeline.runner import _visible_statements


def _fact() -> Statement:
    return Statement(
        id="S1",
        text="Germany averages 34.2 hours of work per week.",
        span=Span(start=0, end=47, text="Germany averages 34.2 hours of work per week."),
        kind=StatementKind.FACT,
        checkworthy=True,
        scope=Scope(),
        verdict=None,
    )


def _narrative() -> Statement:
    return Statement(
        id="S2",
        text="Germany works the least.",
        span=Span(start=49, end=74, text="Germany works the least."),
        kind=StatementKind.IMPLIED_CONCLUSION,
        checkworthy=False,
        scope=Scope(),
        layer=StatementLayer.NARRATIVE,
        narrative=NarrativeAnalysis(
            pattern="composition_effect",
            framing_summary="Frames Germany as the least-working outlier without "
            "separating part-time work.",
            missing_context=["Part-time share in Germany"],
            evidence=[],
        ),
    )


def test_the_default_result_hides_narratives_and_keeps_statement_ids() -> None:
    """Regression test (D-H): pure fact analysis must not contain the framing statement,
    and the remaining statement ids stay stable so citations do not shift."""
    visible = _visible_statements([_fact(), _narrative()], include_narratives=False)
    assert [s.id for s in visible] == ["S1"]
    assert all(s.layer is StatementLayer.FACT for s in visible)


def test_including_narratives_keeps_them_in_the_separate_section() -> None:
    """With the flag set, the narrative statement stays in the result with its framing
    analysis and no verdict, so rendering can place it in the framing section."""
    visible = _visible_statements([_fact(), _narrative()], include_narratives=True)
    assert [s.id for s in visible] == ["S1", "S2"]
    narrative = visible[1]
    assert narrative.verdict is None
    assert narrative.narrative is not None
    assert narrative.narrative.pattern == "composition_effect"


def test_a_narrative_statement_cannot_change_the_overall_verdict() -> None:
    """Rule 4: narrative statements carry no verdict, so the overall verdict over the
    fact and narrative statements equals the verdict over the facts alone."""
    fact = _fact().model_copy(update={"verdict": Verdict.TRUE})
    narrative = _narrative()
    assert narrative.verdict is None
    assert overall_verdict([fact.verdict, narrative.verdict]) is overall_verdict([fact.verdict])


def _result_with_statements(statements: list[Statement]) -> FactCheckResult:
    return FactCheckResult(
        id="fc_test",
        job_id="job_test",
        status="complete",
        input=InputInfo(type="text", text="Germany averages 34.2 hours of work per week."),
        detected_language="en",
        response_language="en",
        include_narratives=True,
        overall_verdict=Verdict.TRUE,
        statements=statements,
        pipeline=PipelineInfo(corpus_version="sha256:test", config_hash="sha256:test"),
        created_at=datetime.now(UTC),
        completed_at=datetime.now(UTC),
    )


def test_the_compact_report_never_contains_narrative_content() -> None:
    """§4.5 surface boundary: compact output stays fact-only even when the result was
    requested with narratives, even if a narrative statement carries stale fact fields."""
    narrative = _narrative().model_copy(
        update={
            "what_is_missing": [
                WhatIsMissing(text="Narrative-only omitted context.", evidence=["E1"])
            ]
        }
    )
    compact = build_compact(_result_with_statements([_fact(), narrative]))
    rendered = compact.model_dump_json()
    assert "Narrative-only omitted context." not in rendered
    assert "Frames Germany" not in rendered
    assert "composition_effect" not in rendered
    assert compact.missing_contexts == []
