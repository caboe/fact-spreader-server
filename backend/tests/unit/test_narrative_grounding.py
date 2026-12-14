# SPDX-License-Identifier: AGPL-3.0-or-later
"""Narrative grounding in code (docs/PLAN_NARRATIVE_STATEMENTS.md Phase 2, registry rule 5).

The framing analysis produced at extraction is only as good as its grounding:
an unknown pattern id must be dropped, the known pattern's related confounders
must be folded into ``missing_context`` from the methodology registry, and
``evidence`` must stay a subset of the evidence the check actually produced.
These tests pin that behaviour over plain data — no model, no corpus, no
retrieval. They exist because the report renders whatever the pipeline stored;
silently keeping a made-up pattern id would mislead the reader.
"""

from __future__ import annotations

from app.contracts.api import NarrativeAnalysis
from app.pipeline.runner import _ground_narrative
from app.services.methodology import Confounder, Methodology


def _methodology() -> Methodology:
    from app.services.methodology import Checklist

    return Methodology(
        checklists={
            "labor_statistics": Checklist(
                topic="labor_statistics",
                name="Labor Statistics",
                version="2026-11-16",
                domain_tags=("labor", "work", "employment"),
                staleness_days=1095,
                confounders=(
                    Confounder(
                        id="part_time_share",
                        label="Part-time share",
                        retrieval_hint="part-time share by sex",
                        retrieval_hint_de="Teilzeitquote Geschlecht",
                    ),
                    Confounder(
                        id="age",
                        label="Age structure",
                        retrieval_hint="average age of workforce",
                    ),
                ),
            ),
            "crime_statistics": Checklist(
                topic="crime_statistics",
                name="Crime Statistics",
                version="2026-11-16",
                domain_tags=("crime", "police", "suspects"),
                staleness_days=1095,
                confounders=(
                    Confounder(
                        id="suspects_vs_convicted",
                        label="Suspects are not convicted offenders",
                        retrieval_hint="suspects versus convicted",
                    ),
                ),
            ),
        },
        patterns={
            "composition_effect": {
                "related_confounders": ["part_time_share", "age", "does_not_exist"],
            },
            "false_causality": {"related_confounders": ["suspects_vs_convicted"]},
            "pattern_without_confounders": {},
            "pattern_with_non_list_confounders": {"related_confounders": "part_time_share"},
        },
        patterns_version="v1",
    )


def test_known_pattern_folds_related_confounder_hints_into_missing_context():
    """A known pattern's related confounders enrich missing_context; ids the
    registry does not know are silently skipped, never stored."""
    grounded = _ground_narrative(
        NarrativeAnalysis(
            pattern="composition_effect",
            framing_summary="Averages hide the mix.",
            missing_context=["Average weekly hours"],
        ),
        methodology=_methodology(),
        topics=["labor_statistics"],
        language="en",
        evidence_ids=set(),
    )
    assert grounded.pattern == "composition_effect"
    assert grounded.missing_context == [
        "Average weekly hours",
        "Part-time share",
        "Age structure",
    ]


def test_unknown_pattern_is_dropped_and_missing_context_left_alone():
    """Rule 5 enforced in code: a pattern id the registry does not contain
    never survives into the result, and nothing is folded in."""
    grounded = _ground_narrative(
        NarrativeAnalysis(
            pattern="made_up_pattern",
            framing_summary="Loose claim.",
            missing_context=["Something"],
        ),
        methodology=_methodology(),
        topics=["labor_statistics"],
        language="en",
        evidence_ids=set(),
    )
    assert grounded.pattern is None
    assert grounded.missing_context == ["Something"]


def test_evidence_is_intersected_with_the_evidence_the_check_produced():
    """Narrative evidence must be a subset of the result evidence ids; ids the
    check never produced are dropped in code."""
    grounded = _ground_narrative(
        NarrativeAnalysis(
            pattern=None,
            framing_summary="Loose claim.",
            evidence=["E1", "E99", "E2"],
        ),
        methodology=_methodology(),
        topics=[],
        language="en",
        evidence_ids={"E1", "E2"},
    )
    assert grounded.evidence == ["E1", "E2"]


def test_german_response_folds_the_german_hint():
    """The folded hint follows the response language: a German report gets the
    German checklist phrase, not the English label."""
    grounded = _ground_narrative(
        NarrativeAnalysis(
            pattern="composition_effect",
            framing_summary="Durchschnitte verdecken die Mischung.",
            missing_context=[],
        ),
        methodology=_methodology(),
        topics=["labor_statistics"],
        language="de",
        evidence_ids=set(),
    )
    assert grounded.missing_context == ["Teilzeitquote Geschlecht", "Age structure"]


def test_hint_already_covered_by_the_models_entry_is_not_duplicated():
    """Dedup in both directions: an entry that already names the confounder
    (or is named by the hint) suppresses the duplicate."""
    grounded = _ground_narrative(
        NarrativeAnalysis(
            pattern="composition_effect",
            framing_summary="Mix hides the rest.",
            missing_context=["The high part-time share"],
        ),
        methodology=_methodology(),
        topics=["labor_statistics"],
        language="en",
        evidence_ids=set(),
    )
    assert grounded.missing_context == ["The high part-time share", "Age structure"]


def test_pattern_without_related_confounders_leaves_missing_context_unchanged():
    """Patterns that declare no related confounders (or declare them in a
    malformed way) ground to themselves: no crash, no invention."""
    methodology = _methodology()
    grounded = _ground_narrative(
        NarrativeAnalysis(pattern="pattern_without_confounders", framing_summary="x"),
        methodology=methodology,
        topics=["labor_statistics"],
        language="en",
        evidence_ids=set(),
    )
    assert grounded.missing_context == []
    grounded_malformed = _ground_narrative(
        NarrativeAnalysis(pattern="pattern_with_non_list_confounders", framing_summary="x"),
        methodology=methodology,
        topics=["labor_statistics"],
        language="en",
        evidence_ids=set(),
    )
    assert grounded_malformed.missing_context == []


def test_routing_prefers_the_narrative_topic_checklist():
    """Confounder ids resolve through the routed checklist first; a confounder
    only another checklist declares is still found as the fallback."""
    grounded = _ground_narrative(
        NarrativeAnalysis(pattern="false_causality", framing_summary="x", missing_context=[]),
        methodology=_methodology(),
        topics=["crime_statistics"],
        language="en",
        evidence_ids=set(),
    )
    assert grounded.missing_context == ["Suspects are not convicted offenders"]
