# SPDX-License-Identifier: AGPL-3.0-or-later
"""Narrative gold labels and metrics in the evaluation tool (Phase 2).

The scorer must stay green on the committed Phase 9 baseline, whose
predictions predate the narrative fields: a prediction without a ``narratives``
key makes the narrative metrics read "not recorded", never a failure. A live
prediction that carries narrative statements is scored by pattern hit, layer
hit and token-subset coverage of the gold missing-context entries. Plain
data throughout — no network, no model.
"""

from __future__ import annotations

from app.tools.eval import Case, score


def _case(
    case_id: str,
    pattern: str | None = None,
    missing_context: tuple[str, ...] = (),
) -> Case:
    return Case(
        id=case_id,
        text="claim",
        expected="true_but_misleading",
        flags=frozenset(),
        expected_layer="narrative" if pattern else None,
        expected_pattern=pattern,
        expected_missing_context=missing_context,
    )


def _prediction(case_id: str, narratives=None) -> dict:
    prediction = {
        "predicted_verdict": "true_but_misleading",
        "latency_ms": 5000,
        "cost_usd": 0.0,
        "gate_downgraded": False,
        "gate_min_quality": ["B"],
        "has_rendering": False,
    }
    if narratives is not None:
        prediction["narratives"] = narratives
    return prediction


def test_case_without_gold_narrative_is_not_scored_for_narratives():
    """Cases without expected_narrative contribute nothing to the metrics."""
    metrics = score([_case("claim-002")], {"claim-002": _prediction("claim-002")})
    assert metrics["narrative"] == {"cases": 0}


def test_baseline_prediction_without_narratives_reads_not_recorded_not_failed():
    """The committed baseline predates narrative recording: gold labels are
    present but the predictions carry no statement data, so the metrics say
    'not recorded' instead of failing — this is what keeps the recorded
    evaluation green."""
    cases = [_case("claim-001", "false_causality", ("suspects versus convicted",))]
    metrics = score(cases, {"claim-001": _prediction("claim-001")})
    assert metrics["narrative"] == {"cases": 0, "not_recorded": 1}


def test_recorded_narrative_scores_pattern_layer_and_context_coverage():
    """A live prediction with narrative statements is scored: exact pattern
    hit, layer hit, and gold entries covered by token-subset matching."""
    cases = [
        _case(
            "claim-001",
            "false_causality",
            ("suspects are not convicted offenders", "population base rate"),
        ),
        _case("claim-009", "composition_effect", ("part-time share",)),
    ]
    predictions = {
        "claim-001": _prediction(
            "claim-001",
            [
                {
                    "layer": "narrative",
                    "pattern": "false_causality",
                    "missing_context": [
                        "Suspects are NOT convicted offenders, unlike the claim's implication",
                        "The population base rate of the comparison group",
                    ],
                }
            ],
        ),
        "claim-009": _prediction(
            "claim-009",
            [{"layer": "narrative", "pattern": "cherry_picking", "missing_context": []}],
        ),
    }
    metrics = score(cases, predictions)
    narrative = metrics["narrative"]
    assert narrative["cases"] == 2
    assert narrative["pattern_hit_rate"] == 0.5
    assert narrative["layer_hit_rate"] == 1.0
    assert narrative["missing_context_coverage"] == 0.5


def test_empty_recorded_narratives_score_zero_not_not_recorded():
    """A prediction that records an empty narrative list is a genuine miss
    (the pipeline produced no narrative statement), not a missing record."""
    cases = [_case("claim-001", "false_causality", ("base rate",))]
    metrics = score(cases, {"claim-001": _prediction("claim-001", [])})
    narrative = metrics["narrative"]
    assert narrative["cases"] == 1
    assert narrative["pattern_hit_rate"] == 0.0
    assert narrative["layer_hit_rate"] == 0.0
    assert narrative["missing_context_coverage"] == 0.0
