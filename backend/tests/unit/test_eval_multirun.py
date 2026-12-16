"""Multi-run evaluation replay: means, confusion matrix, flags and stability.

The committed baseline is three runs because one run of 25 cases is noisy. The replay must
aggregate the runs (mean/min/max), keep a confusion matrix, show accuracy by required flag,
and expose cases whose verdict flips between runs.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.tools.eval import (
    VERDICTS,
    Case,
    case_stability,
    confusion_matrix,
    flag_summary,
    load_cases,
    load_predictions,
    score_runs,
)

REPO = Path(__file__).resolve().parents[3]


def _case(case_id: str, expected: str, flags: tuple[str, ...] = ()) -> Case:
    return Case(id=case_id, text="claim", expected=expected, flags=frozenset(flags))


def _prediction(predicted: str | None, **extra: object) -> dict:
    return {"id": "x", "predicted_verdict": predicted, "latency_ms": 1000, **extra}


def test_confusion_matrix_counts_expected_rows_and_no_verdict_column() -> None:
    cases = [_case("c1", "true"), _case("c2", "false"), _case("c3", "true")]
    predictions = {
        "c1": _prediction("true"),
        "c2": _prediction("insufficient_evidence"),
        "c3": _prediction(None, error={"code": "failed"}),
    }
    matrix = confusion_matrix(cases, predictions)
    assert matrix["true"]["true"] == 1
    assert matrix["true"]["none"] == 1
    assert matrix["false"]["insufficient_evidence"] == 1


def test_flag_summary_reports_accuracy_for_each_required_flag() -> None:
    cases = [
        _case("c1", "true", ("cross_lingual",)),
        _case("c2", "false", ("cross_lingual", "stale")),
        _case("c3", "true"),
    ]
    predictions = {
        "c1": _prediction("true"),
        "c2": _prediction("false"),
        "c3": _prediction("false"),
    }
    summary = flag_summary(cases, predictions)
    assert summary["cross_lingual"] == {"cases": ["c1", "c2"], "correct": 2, "accuracy": 1.0}
    assert summary["stale"] == {"cases": ["c2"], "correct": 1, "accuracy": 1.0}
    assert summary["injection"] == {"cases": [], "correct": 0, "accuracy": None}


def test_case_stability_keeps_each_runs_verdict_gate_and_error() -> None:
    cases = [_case("c1", "true"), _case("c2", "false")]
    runs = [
        {"c1": _prediction("true"), "c2": _prediction("false", gate_downgraded=True)},
        {"c1": _prediction("false"), "c2": _prediction(None, error={"code": "failed"})},
    ]
    rows = case_stability(cases, runs)
    assert rows[0]["predicted"] == ["true", "false"]
    assert rows[0]["hits"] == 1
    assert rows[0]["gate_downgraded"] == 0
    assert rows[1]["hits"] == 1
    assert rows[1]["gate_downgraded"] == 1
    assert rows[1]["errors"] == 1


def test_score_runs_aggregates_mean_min_max_flags_and_matrix() -> None:
    cases = [_case("c1", "true", ("cross_lingual",)), _case("c2", "false"), _case("c3", "true")]
    runs = [
        {"c1": _prediction("true"), "c2": _prediction("false"), "c3": _prediction("true")},
        {
            "c1": _prediction("false"),
            "c2": _prediction("insufficient_evidence"),
            "c3": _prediction("true"),
        },
        {
            "c1": _prediction("true"),
            "c2": _prediction("false"),
            "c3": _prediction("false"),
        },
    ]
    report = score_runs(cases, runs)
    assert report["runs"] == 3
    aggregate = report["aggregate"]
    assert aggregate["accuracy"]["min"] == pytest.approx(1 / 3, abs=1e-4)
    assert aggregate["accuracy"]["max"] == pytest.approx(1.0, abs=1e-4)
    assert aggregate["accuracy"]["mean"] == pytest.approx((1 + 1 / 3 + 2 / 3) / 3, abs=1e-4)
    matrix = report["confusion_matrix"]
    assert matrix["true"] == {
        "true": 4,
        "true_but_misleading": 0,
        "partially_false": 0,
        "false": 2,
        "contested": 0,
        "insufficient_evidence": 0,
        "not_checkable": 0,
        "none": 0,
    }
    assert matrix["false"]["false"] == 2
    assert matrix["false"]["insufficient_evidence"] == 1
    assert report["per_flag"]["cross_lingual"]["correct_per_run"] == [1, 0, 1]
    assert report["per_flag"]["cross_lingual"]["mean_accuracy"] == pytest.approx(2 / 3, abs=1e-4)
    assert report["cases"][1]["hits"] == 2


def test_score_runs_refuses_an_empty_run_list() -> None:
    with pytest.raises(SystemExit):
        score_runs([_case("c1", "true")], [])


def test_committed_baseline_b_runs_cover_every_case() -> None:
    cases = load_cases(REPO / "tests" / "eval" / "claims.jsonl")
    ids = {case.id for case in cases}
    for run in (1, 2, 3):
        predictions = load_predictions(
            REPO / "tests" / "eval" / f"predictions.baseline-2026-12-16-run{run}.jsonl"
        )
        assert set(predictions) == ids
        assert all(p["predicted_verdict"] in VERDICTS for p in predictions.values())
