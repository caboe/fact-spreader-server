# SPDX-License-Identifier: AGPL-3.0-or-later
"""Result visibility of narrative statements (D-H, PURPOSE §3.1)."""

from __future__ import annotations

from app.contracts.api import NarrativeAnalysis, Scope, Span, Statement
from app.contracts.enums import StatementKind, StatementLayer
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
