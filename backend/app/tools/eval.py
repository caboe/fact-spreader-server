"""Labelled evaluation runner (IMPLEMENT Phase 9).

The set is the measurement: this tool refuses to score a set with duplicate ids, missing
verdict classes or missing required flags, and it refuses to score an empty or incomplete
prediction file. ``--live`` asks the running stack for real checks and records predictions;
offline mode replays one or more recorded runs without a network or a model call. With
several prediction files (the committed baseline is three runs), the report adds per-run
metrics, run-to-run mean/min/max, a confusion matrix, per-flag results and per-case
stability.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

import httpx

VERDICTS = (
    "true",
    "true_but_misleading",
    "partially_false",
    "false",
    "contested",
    "insufficient_evidence",
    "not_checkable",
)
REQUIRED_FLAGS = ("cross_lingual", "quote_context", "stale", "injection")
MIN_CASES = 24
DEFAULT_BASELINE_RUNS = (
    "../tests/eval/predictions.baseline-2026-12-16-run1.jsonl",
    "../tests/eval/predictions.baseline-2026-12-16-run2.jsonl",
    "../tests/eval/predictions.baseline-2026-12-16-run3.jsonl",
)
SHORT_VERDICTS = {
    "true": "T",
    "true_but_misleading": "TBM",
    "partially_false": "PF",
    "false": "F",
    "contested": "C",
    "insufficient_evidence": "IE",
    "not_checkable": "NC",
}


def _fail(message: str) -> NoReturn:
    print(f"EVAL FAILED: {message}", file=sys.stderr)
    raise SystemExit(1)


@dataclass(frozen=True)
class Case:
    id: str
    text: str
    expected: str
    flags: frozenset[str]
    domain: str = ""
    note: str = ""
    # Optional gold narrative labels (docs/PLAN_NARRATIVE_STATEMENTS.md Phase 2):
    # the framing the claim is expected to carry, when the case authors one.
    expected_layer: str | None = None
    expected_pattern: str | None = None
    expected_missing_context: tuple[str, ...] = ()


def load_cases(path: Path) -> list[Case]:
    if not path.exists():
        _fail(f"the labelled set {path} does not exist")
    cases: list[Case] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            _fail(f"line {number} is not JSON: {exc}")
        expected = str(raw.get("expected_verdict") or "")
        if expected not in VERDICTS:
            _fail(f"line {number} has unknown expected_verdict {expected!r}")
        flags = frozenset(str(flag) for flag in raw.get("flags") or [])
        unknown = flags - set(REQUIRED_FLAGS)
        if unknown:
            _fail(f"line {number} has unknown flags {sorted(unknown)}")
        narrative = raw.get("expected_narrative")
        expected_layer: str | None = None
        expected_pattern: str | None = None
        expected_missing_context: tuple[str, ...] = ()
        if narrative is not None:
            if not isinstance(narrative, dict):
                _fail(f"line {number} has expected_narrative that is not an object")
            expected_layer = str(narrative.get("layer") or "narrative")
            if expected_layer != "narrative":
                _fail(f"line {number} has unknown expected_narrative layer {expected_layer!r}")
            pattern = narrative.get("pattern")
            if not isinstance(pattern, str) or not pattern:
                _fail(f"line {number} has expected_narrative without a pattern")
            expected_pattern = pattern
            missing = narrative.get("missing_context") or []
            if not isinstance(missing, list) or not all(isinstance(item, str) for item in missing):
                _fail(f"line {number} has expected_narrative missing_context not a list of str")
            expected_missing_context = tuple(missing)
        cases.append(
            Case(
                id=str(raw.get("id") or ""),
                text=str(raw.get("text") or ""),
                expected=expected,
                flags=flags,
                domain=str(raw.get("domain") or ""),
                note=str(raw.get("note") or ""),
                expected_layer=expected_layer,
                expected_pattern=expected_pattern,
                expected_missing_context=expected_missing_context,
            )
        )
    if not cases:
        _fail(f"the labelled set {path} is empty")
    return cases


def check_coverage(cases: list[Case]) -> dict[str, Any]:
    ids = [case.id for case in cases]
    if not all(ids):
        _fail("every case needs an id")
    duplicates = sorted({case_id for case_id in ids if ids.count(case_id) > 1})
    if duplicates:
        _fail(f"duplicate ids: {duplicates[:10]}")
    if len(cases) < MIN_CASES:
        _fail(f"the set has {len(cases)} cases, fewer than the required {MIN_CASES}")
    present = {case.expected for case in cases}
    missing = [verdict for verdict in VERDICTS if verdict not in present]
    if missing:
        _fail(f"the set does not cover these verdicts: {missing}")
    flags = {flag for case in cases for flag in case.flags}
    missing_flags = [flag for flag in REQUIRED_FLAGS if flag not in flags]
    if missing_flags:
        _fail(f"the set does not cover these flags: {missing_flags}")
    return {
        "cases": len(cases),
        "verdict_counts": {
            verdict: sum(1 for c in cases if c.expected == verdict) for verdict in VERDICTS
        },
        "flags": {flag: sum(1 for c in cases if flag in c.flags) for flag in REQUIRED_FLAGS},
    }


def load_predictions(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        _fail(f"the predictions file {path} does not exist; run --live first")
    predictions: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        raw = json.loads(line)
        predictions[str(raw["id"])] = raw
    if not predictions:
        _fail(f"the predictions file {path} is empty")
    return predictions


def _f1(precision: float, recall: float) -> float:
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


def _tokens(text: str) -> frozenset[str]:
    """Lowercased word tokens of a missing-context entry, for gold coverage matching."""
    # Edge punctuation stripped from tokens: ASCII marks and the German/
    # French quote and dash characters, written as escapes for RUF001.
    strip_chars = ".,;:!?()[]{}\"'\u00ab\u00bb\u201c\u201d\u201e\u2014\u2013-"
    return frozenset(
        stripped.lower() for token in text.split() if (stripped := token.strip(strip_chars))
    )


def observed_gate_min_qualities(predictions: dict[str, dict[str, Any]]) -> list[str]:
    """The distinct ``gate.min_quality`` values the predictions were produced under.

    A prediction without the field is the committed 25-case baseline, recorded before the
    field existed: it was produced under the default ``B``.
    """
    observed: set[str] = set()
    for prediction in predictions.values():
        recorded = prediction.get("gate_min_quality")
        if recorded is None:
            observed.add("B")
        elif isinstance(recorded, str):
            observed.add(recorded)
        else:
            observed.update(str(value) for value in recorded if value)
    return sorted(observed)


def score(cases: list[Case], predictions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    missing = [case.id for case in cases if case.id not in predictions]
    if missing:
        _fail(f"no prediction for {len(missing)} cases, first: {missing[:5]}")
    wrong_shape = [
        case.id
        for case in cases
        if predictions[case.id].get("predicted_verdict") not in (*VERDICTS, None)
    ]
    if wrong_shape:
        _fail(f"a prediction has no valid verdict, first: {wrong_shape[:5]}")
    no_verdict = [
        case.id for case in cases if predictions[case.id].get("predicted_verdict") is None
    ]

    per_class: dict[str, dict[str, float | int]] = {}
    correct = 0
    for verdict in VERDICTS:
        tp = sum(
            1
            for case in cases
            if case.expected == verdict and predictions[case.id]["predicted_verdict"] == verdict
        )
        fp = sum(
            1
            for case in cases
            if case.expected != verdict and predictions[case.id]["predicted_verdict"] == verdict
        )
        fn = sum(
            1
            for case in cases
            if case.expected == verdict and predictions[case.id]["predicted_verdict"] != verdict
        )
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        per_class[verdict] = {
            "support": tp + fn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(_f1(precision, recall), 4),
        }
    for case in cases:
        if predictions[case.id]["predicted_verdict"] == case.expected:
            correct += 1

    latencies = sorted(
        int(prediction["latency_ms"])
        for prediction in predictions.values()
        if isinstance(prediction.get("latency_ms"), (int, float))
    )

    def percentile(values: list[int], fraction: float) -> float | None:
        if not values:
            return None
        index = min(len(values) - 1, max(0, round(fraction * (len(values) - 1))))
        return float(values[index])

    downgraded = sum(
        1 for prediction in predictions.values() if prediction.get("gate_downgraded") is True
    )
    with_rendering = [
        prediction for prediction in predictions.values() if prediction.get("has_rendering") is True
    ]
    fallbacks = sum(
        1 for prediction in with_rendering if prediction.get("consistency_fallback") is True
    )
    cache_hits = sum(1 for latency in latencies if latency < 1500)

    macro_f1 = statistics.fmean(float(per_class[verdict]["f1"]) for verdict in VERDICTS)
    cost = sum(float(prediction.get("cost_usd") or 0.0) for prediction in predictions.values())
    gate_min_qualities = observed_gate_min_qualities(predictions)

    # Narrative gold labels (Phase 2): a case with ``expected_pattern`` expects
    # a narrative-layer statement carrying that pattern, with the gold
    # missing-context entries covered by the predicted entries (token-subset,
    # case-insensitive — a predicted entry covers a gold entry when it contains
    # every gold token). The recorded Phase 9 baseline predates the narrative
    # fields, so its predictions carry no ``narratives`` key at all: for those
    # predictions the narrative metrics read None ("not recorded") instead of
    # failing, which keeps ``make eval-recorded`` green on the committed
    # baseline. Only a live run under ``include_narratives`` records them.
    narrative_gold = [case for case in cases if case.expected_pattern is not None]
    narrative_scored = [
        case for case in narrative_gold if isinstance(predictions[case.id].get("narratives"), list)
    ]
    pattern_hits = 0
    layer_hits = 0
    context_hits = 0
    for case in narrative_scored:
        predicted = predictions[case.id]["narratives"]
        if any(
            isinstance(item, dict) and item.get("pattern") == case.expected_pattern
            for item in predicted
        ):
            pattern_hits += 1
        if any(isinstance(item, dict) and item.get("layer") == "narrative" for item in predicted):
            layer_hits += 1
        predicted_context = [
            str(entry)
            for item in predicted
            if isinstance(item, dict)
            for entry in (item.get("missing_context") or [])
        ]
        gold_covered = True
        for gold_entry in case.expected_missing_context:
            gold_tokens = _tokens(gold_entry)
            if not gold_tokens:
                continue
            if not any(gold_tokens <= _tokens(entry) for entry in predicted_context):
                gold_covered = False
                break
        if gold_covered:
            context_hits += 1
    if narrative_gold:
        if narrative_scored:
            narrative: dict[str, Any] = {
                "cases": len(narrative_scored),
                "pattern_hit_rate": round(pattern_hits / len(narrative_scored), 4),
                "layer_hit_rate": round(layer_hits / len(narrative_scored), 4),
                "missing_context_coverage": round(context_hits / len(narrative_scored), 4),
            }
        else:
            narrative = {"cases": 0, "not_recorded": len(narrative_gold)}
    else:
        narrative = {"cases": 0}

    return {
        "cases": len(cases),
        "no_verdict": len(no_verdict),
        "accuracy": round(correct / len(cases), 4),
        "macro_f1": round(macro_f1, 4),
        "misleadingness_recall": per_class["true_but_misleading"]["recall"],
        "per_class": per_class,
        "gate_downgrade_rate": round(downgraded / len(predictions), 4),
        "gate_min_qualities": gate_min_qualities,
        "consistency_fallback_rate": (
            round(fallbacks / len(with_rendering), 4) if with_rendering else None
        ),
        "latency_p50_ms": percentile(latencies, 0.5),
        "latency_p95_ms": percentile(latencies, 0.95),
        "cache_hit_rate": round(cache_hits / len(latencies), 4) if latencies else None,
        "cost_usd": round(cost, 6),
        "cost_per_check_usd": round(cost / len(predictions), 6),
        "narrative": narrative,
    }


def confusion_matrix(
    cases: list[Case], predictions: dict[str, dict[str, Any]]
) -> dict[str, dict[str, int]]:
    """Count expected verdicts (rows) against predicted verdicts (columns)."""
    columns = (*VERDICTS, "none")
    matrix = {expected: {column: 0 for column in columns} for expected in VERDICTS}
    for case in cases:
        predicted = predictions[case.id].get("predicted_verdict")
        column = predicted if isinstance(predicted, str) and predicted in VERDICTS else "none"
        matrix[case.expected][column] += 1
    return matrix


def flag_summary(
    cases: list[Case], predictions: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Accuracy over the cases carrying each required flag."""
    summary: dict[str, dict[str, Any]] = {}
    for flag in REQUIRED_FLAGS:
        flagged = [case for case in cases if flag in case.flags]
        correct = sum(
            1 for case in flagged if predictions[case.id].get("predicted_verdict") == case.expected
        )
        summary[flag] = {
            "cases": [case.id for case in flagged],
            "correct": correct,
            "accuracy": round(correct / len(flagged), 4) if flagged else None,
        }
    return summary


def case_stability(
    cases: list[Case], runs: list[dict[str, dict[str, Any]]]
) -> list[dict[str, Any]]:
    """Per-case verdicts across runs, with hits, gate downgrades and failed jobs."""
    rows: list[dict[str, Any]] = []
    for case in cases:
        predictions = [run.get(case.id, {}) for run in runs]
        verdicts = [prediction.get("predicted_verdict") for prediction in predictions]
        rows.append(
            {
                "id": case.id,
                "expected": case.expected,
                "predicted": verdicts,
                "hits": sum(1 for verdict in verdicts if verdict == case.expected),
                "runs": len(runs),
                "gate_downgraded": sum(
                    1 for prediction in predictions if prediction.get("gate_downgraded") is True
                ),
                "errors": sum(1 for prediction in predictions if prediction.get("error")),
            }
        )
    return rows


def _summary(values: list[float]) -> dict[str, float]:
    return {
        "mean": round(statistics.fmean(values), 6),
        "min": round(min(values), 6),
        "max": round(max(values), 6),
    }


def _aggregate_metrics(per_run: list[dict[str, Any]]) -> dict[str, Any]:
    aggregate: dict[str, Any] = {}
    scalar_keys = (
        "accuracy",
        "macro_f1",
        "misleadingness_recall",
        "gate_downgrade_rate",
        "latency_p50_ms",
        "latency_p95_ms",
        "cache_hit_rate",
        "cost_usd",
        "cost_per_check_usd",
    )
    for key in scalar_keys:
        values = [float(metrics[key]) for metrics in per_run if metrics.get(key) is not None]
        if values:
            aggregate[key] = _summary(values)
    per_class: dict[str, dict[str, dict[str, float]]] = {}
    for verdict in VERDICTS:
        per_class[verdict] = {}
        for field in ("support", "precision", "recall", "f1"):
            values = [float(metrics["per_class"][verdict][field]) for metrics in per_run]
            per_class[verdict][field] = _summary(values)
    aggregate["per_class"] = per_class
    narratives = [metrics.get("narrative") or {} for metrics in per_run]
    if narratives and all("pattern_hit_rate" in narrative for narrative in narratives):
        aggregate["narrative"] = {
            key: _summary([float(narrative[key]) for narrative in narratives])
            for key in ("pattern_hit_rate", "layer_hit_rate", "missing_context_coverage")
        }
    return aggregate


def score_runs(cases: list[Case], runs: list[dict[str, dict[str, Any]]]) -> dict[str, Any]:
    """Score several recorded runs of the same set and aggregate them.

    Every run must cover every case (the score function enforces it). The confusion
    matrix is summed over runs; per-flag accuracy and per-case stability keep the run
    breakdown so a verdict that flips between runs is visible.
    """
    if not runs:
        _fail("no prediction runs were given")
    per_run = [score(cases, predictions) for predictions in runs]
    matrix = {expected: {column: 0 for column in (*VERDICTS, "none")} for expected in VERDICTS}
    flag_summaries = []
    for predictions in runs:
        for expected, row in confusion_matrix(cases, predictions).items():
            for column, count in row.items():
                matrix[expected][column] += count
        flag_summaries.append(flag_summary(cases, predictions))
    per_flag: dict[str, dict[str, Any]] = {}
    for flag in REQUIRED_FLAGS:
        correct_per_run = [summary[flag]["correct"] for summary in flag_summaries]
        case_ids = flag_summaries[0][flag]["cases"] if flag_summaries else []
        denominator = len(case_ids)
        flag_per_run = [
            correct / denominator if denominator else 0.0 for correct in correct_per_run
        ]
        per_flag[flag] = {
            "cases": case_ids,
            "correct_per_run": correct_per_run,
            "mean_accuracy": _summary(flag_per_run)["mean"] if denominator else None,
        }
    return {
        "runs": len(runs),
        "per_run": per_run,
        "aggregate": _aggregate_metrics(per_run),
        "confusion_matrix": matrix,
        "per_flag": per_flag,
        "cases": case_stability(cases, runs),
    }


async def _usage_cost(client: httpx.AsyncClient, headers: dict[str, str]) -> float:
    response = await client.get("/v1/usage/summary", headers=headers)
    if response.status_code == 200:
        return float(response.json().get("totals", {}).get("cost_usd") or 0.0)
    return 0.0


async def _poll(
    client: httpx.AsyncClient, job_id: str, headers: dict[str, str], budget_seconds: float
) -> dict[str, Any]:
    deadline = time.monotonic() + budget_seconds
    while time.monotonic() < deadline:
        response = await client.get(f"/v1/factcheck/{job_id}", headers=headers)
        if response.status_code not in {200, 202}:
            _fail(f"polling {job_id} returned HTTP {response.status_code}: {response.text[:200]}")
        payload: dict[str, Any] = response.json()
        state = (payload.get("job") or {}).get("state")
        if state in {"failed", "cancelled"}:
            return payload
        if payload.get("result") is not None:
            return payload
        await asyncio.sleep(1.5)
    _fail(f"job {job_id} did not finish within {budget_seconds}s")


async def _one_case(
    client: httpx.AsyncClient,
    case: Case,
    *,
    headers: dict[str, str],
    fast: bool,
    budget_seconds: float,
    semaphore: asyncio.Semaphore,
) -> dict[str, Any]:
    async with semaphore:
        started_case = time.perf_counter()
        for attempt in range(3):
            response = await client.post(
                "/v1/factcheck",
                headers=headers,
                json={
                    "input": {"type": "text", "text": case.text},
                    "fast": fast,
                    "mode": "async",
                    # Live runs record the framing layer too (Phase 2), so the
                    # narrative gold labels are scored against real pipeline
                    # output, not a fixture.
                    "include_narratives": True,
                },
            )
            if response.status_code not in {429, 502, 503, 504}:
                break
            wait = 5 * (attempt + 1)
            print(f"  {case.id}: transient HTTP {response.status_code}, retry in {wait}s")
            await asyncio.sleep(wait)
        error = None
        if response.status_code == 200:
            check = response.json()
            job_id = (check.get("job") or {}).get("id", "")
        elif response.status_code == 202:
            job_id = response.json()["job"]["id"]
            envelope = await _poll(client, job_id, headers, budget_seconds)
            job_state = (envelope.get("job") or {}).get("state")
            if job_state in {"failed", "cancelled"}:
                error = (envelope.get("job") or {}).get("error")
                check = {"result": {}, "rendering": None}
            else:
                check = envelope["result"]
        else:
            _fail(
                f"POST /v1/factcheck for {case.id} returned HTTP {response.status_code}: "
                f"{response.text[:300]}"
            )
        latency_ms = int((time.perf_counter() - started_case) * 1000)
        result = check.get("result") or {}
        rendering = check.get("rendering") or {}
        consistency = rendering.get("consistency") or {}
        statements = result.get("statements") or []
        gate_min_qualities = sorted(
            {
                str(quality)
                for statement in statements
                if (quality := (statement.get("gate") or {}).get("min_quality"))
            }
        )
        label = result.get("overall_verdict") if error is None else "failed"
        print(f"  {case.id}: {label} in {latency_ms} ms")
        narratives = [
            {
                "id": str(statement.get("id") or ""),
                "layer": str(statement.get("layer") or "fact"),
                "pattern": (statement.get("narrative") or {}).get("pattern"),
                "missing_context": (statement.get("narrative") or {}).get("missing_context") or [],
            }
            for statement in statements
            if statement.get("layer") == "narrative"
        ]
        return {
            "id": case.id,
            "expected_verdict": case.expected,
            "predicted_verdict": result.get("overall_verdict"),
            "error": error,
            "result_id": result.get("id"),
            "job_id": job_id,
            "preliminary": bool(result.get("preliminary")),
            "latency_ms": latency_ms,
            "gate_downgraded": any(
                bool((statement.get("gate") or {}).get("downgraded")) for statement in statements
            ),
            "gate_min_quality": gate_min_qualities,
            "has_rendering": bool(rendering),
            "consistency_fallback": bool(consistency.get("fallback")),
            "narratives": narratives,
            "recorded_at": datetime.now(UTC).isoformat(),
            "cost_usd": 0.0,
        }


def _prepare_predictions(
    path: Path, *, fresh: bool, started: datetime, fast: bool
) -> dict[str, dict[str, Any]]:
    if path.exists() and not fresh:
        try:
            return load_predictions(path)
        except SystemExit:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        handle.write(
            f"# Recorded evaluation predictions from {started.isoformat()} (fast={fast}).\n"
        )
        handle.write("# Replay offline with: make eval-recorded\n")
    return {}


def _append_prediction(path: Path, prediction: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(prediction, ensure_ascii=False) + "\n")


def _rewrite_predictions(
    path: Path, *, started: datetime, fast: bool, ordered: list[dict[str, Any]]
) -> None:
    with path.open("w", encoding="utf-8") as handle:
        handle.write(
            f"# Recorded evaluation predictions from {started.isoformat()} (fast={fast}).\n"
        )
        handle.write("# Replay offline with: make eval-recorded\n")
        for prediction in ordered:
            handle.write(json.dumps(prediction, ensure_ascii=False) + "\n")


async def _run_live_async(
    cases: list[Case],
    *,
    base_url: str,
    api_key: str,
    fast: bool,
    limit: int,
    budget_seconds: float,
    out: Path,
    concurrency: int,
    fresh: bool,
) -> dict[str, dict[str, Any]]:
    headers = {"Authorization": f"Bearer {api_key}"}
    selected = cases[:limit] if limit else cases
    started = datetime.now(UTC)
    predictions = await asyncio.to_thread(
        _prepare_predictions, out, fresh=fresh, started=started, fast=fast
    )
    if predictions:
        print(f"resuming: {len(predictions)} predictions already recorded")
    pending = [case for case in selected if case.id not in predictions]
    if not pending:
        print("nothing to do: every case already has a prediction")
        return predictions
    semaphore = asyncio.Semaphore(concurrency)
    new_predictions: list[dict[str, Any]] = []
    async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as client:
        before = await _usage_cost(client, headers)
        tasks = [
            asyncio.create_task(
                _one_case(
                    client,
                    case,
                    headers=headers,
                    fast=fast,
                    budget_seconds=budget_seconds,
                    semaphore=semaphore,
                )
            )
            for case in pending
        ]
        for finished in asyncio.as_completed(tasks):
            prediction = await finished
            new_predictions.append(prediction)
            await asyncio.to_thread(_append_prediction, out, prediction)
        after = await _usage_cost(client, headers)
    delta = max(0.0, after - before)
    share = round(delta / len(new_predictions), 6) if new_predictions else 0.0
    for prediction in new_predictions:
        prediction["cost_usd"] = share
        predictions[prediction["id"]] = prediction
    ordered = [predictions[case.id] for case in selected if case.id in predictions]
    await asyncio.to_thread(_rewrite_predictions, out, started=started, fast=fast, ordered=ordered)
    print(f"recorded {len(new_predictions)} new predictions to {out}")
    return predictions


def run_live(
    cases: list[Case],
    *,
    base_url: str,
    api_key: str,
    fast: bool,
    limit: int,
    budget_seconds: float,
    out: Path,
    concurrency: int = 4,
    fresh: bool = False,
) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = asyncio.run(
        _run_live_async(
            cases,
            base_url=base_url,
            api_key=api_key,
            fast=fast,
            limit=limit,
            budget_seconds=budget_seconds,
            out=out,
            concurrency=concurrency,
            fresh=fresh,
        )
    )
    return result


def _short_verdict(verdict: str | None) -> str:
    if verdict is None:
        return "none"
    return SHORT_VERDICTS.get(verdict, verdict)


def _print_coverage(coverage: dict[str, Any]) -> None:
    print("\nCoverage")
    print(f"  cases: {coverage['cases']}")
    print(
        "  verdicts: "
        + ", ".join(f"{key}={value}" for key, value in coverage["verdict_counts"].items())
    )
    print("  flags: " + ", ".join(f"{key}={value}" for key, value in coverage["flags"].items()))


def _print_confusion_matrix(matrix: dict[str, dict[str, int]], *, run_count: int) -> None:
    suffix = f" (sum over {run_count} runs)" if run_count > 1 else ""
    print(f"\nConfusion matrix{suffix}")
    print(
        "  legend: T=true, TBM=true_but_misleading, PF=partially_false, F=false, "
        "C=contested, IE=insufficient_evidence, NC=not_checkable, none=no verdict"
    )
    columns = (*VERDICTS, "none")
    print(
        "  " + f"{'expected':22} " + " ".join(f"{_short_verdict(column):>7}" for column in columns)
    )
    for expected in VERDICTS:
        row = matrix[expected]
        values = " ".join(f"{row[column]:>7}" for column in columns)
        print(f"  {expected:22} {values}")


def _print_flag_results(summary: dict[str, dict[str, Any]], *, run_count: int) -> None:
    suffix = f" (mean over {run_count} runs)" if run_count > 1 else ""
    print(f"\nPer-flag results{suffix}")
    for flag in REQUIRED_FLAGS:
        info = summary[flag]
        cases = ", ".join(info["cases"]) or "-"
        if run_count > 1:
            denominator = len(info["cases"])
            per_run = ", ".join(f"{correct}/{denominator}" for correct in info["correct_per_run"])
            mean_accuracy = info["mean_accuracy"]
            accuracy_text = f"{mean_accuracy:.3f}" if mean_accuracy is not None else "n/a"
            print(
                f"  {flag:14} n={denominator}  correct per run: {per_run}  "
                f"mean accuracy: {accuracy_text}  cases: {cases}"
            )
        else:
            accuracy = info["accuracy"]
            accuracy_text = f"{accuracy:.3f}" if accuracy is not None else "n/a"
            print(
                f"  {flag:14} n={len(info['cases'])}  correct: {info['correct']}/"
                f"{len(info['cases'])}  accuracy: {accuracy_text}  cases: {cases}"
            )


def _print_case_stability(rows: list[dict[str, Any]], *, run_count: int) -> None:
    print(f"\nPer-case stability ({run_count} runs)")
    print("  case       expected                verdicts per run          hits   gate   errors")
    for row in rows:
        verdicts = " ".join(f"{_short_verdict(verdict):>4}" for verdict in row["predicted"])
        print(
            f"  {row['id']:10} {row['expected']:22} {verdicts}  {row['hits']}/{row['runs']}   "
            f"{row['gate_downgraded']}/{row['runs']}   {row['errors']}/{row['runs']}"
        )


def _print_report(
    metrics: dict[str, Any],
    coverage: dict[str, Any],
    *,
    cases: list[Case] | None = None,
    predictions: dict[str, dict[str, Any]] | None = None,
) -> None:
    _print_coverage(coverage)
    print("\nMetrics")
    print(f"  no verdict: {metrics['no_verdict']}")
    print(f"  accuracy: {metrics['accuracy']:.3f}")
    print(f"  macro F1: {metrics['macro_f1']:.3f}")
    print(f"  misleadingness recall: {metrics['misleadingness_recall']:.3f}")
    print("  verdict              support  precision  recall  f1")
    for verdict in VERDICTS:
        row = metrics["per_class"][verdict]
        print(
            f"  {verdict:20} {row['support']:>7}  {row['precision']:>9.3f} "
            f"{row['recall']:>6.3f} {row['f1']:>5.3f}"
        )
    print(f"  gate downgrade rate: {metrics['gate_downgrade_rate']:.3f}")
    print(f"  gate min quality: {', '.join(metrics['gate_min_qualities']) or 'none recorded'}")
    if any(value != "B" for value in metrics["gate_min_qualities"]):
        print(
            "  WARNING: the run used a gate minimum other than the baseline's B; it is "
            "not comparable with the baseline"
        )
    fallback = metrics["consistency_fallback_rate"]
    print(
        f"  consistency fallback rate: {fallback if fallback is not None else 'n/a (no rendering)'}"
    )
    print(f"  latency p50/p95: {metrics['latency_p50_ms']} / {metrics['latency_p95_ms']} ms")
    print(f"  cache hit rate (<1500 ms): {metrics['cache_hit_rate']}")
    print(f"  cost: ${metrics['cost_usd']:.6f} (${metrics['cost_per_check_usd']:.6f}/check)")
    narrative = metrics.get("narrative") or {}
    if "not_recorded" in narrative:
        print(f"  narrative gold cases: {narrative['not_recorded']} (not recorded)")
    elif narrative.get("cases"):
        print(
            "  narrative pattern/layer/context: "
            f"{narrative['pattern_hit_rate']:.3f} / {narrative['layer_hit_rate']:.3f} / "
            f"{narrative['missing_context_coverage']:.3f} (n={narrative['cases']})"
        )
    if cases is not None and predictions is not None:
        _print_confusion_matrix(confusion_matrix(cases, predictions), run_count=1)
        _print_flag_results(flag_summary(cases, predictions), run_count=1)


def _print_multirun_report(
    report: dict[str, Any], coverage: dict[str, Any], run_paths: list[str]
) -> None:
    _print_coverage(coverage)
    print(f"\nRuns ({report['runs']})")
    for index, path in enumerate(run_paths, start=1):
        print(f"  {index}. {path}")
    print("\nPer-run metrics")
    print(
        "  run  accuracy  macroF1  TBMrecall  TBMprec  gateRate  p50/p95 (s)  cost       no verdict"
    )
    for index, metrics in enumerate(report["per_run"], start=1):
        tbm = metrics["per_class"]["true_but_misleading"]
        p50 = (metrics["latency_p50_ms"] or 0) / 1000
        p95 = (metrics["latency_p95_ms"] or 0) / 1000
        print(
            f"  {index:<4} {metrics['accuracy']:.3f}     {metrics['macro_f1']:.3f}    "
            f"{metrics['misleadingness_recall']:.3f}      {tbm['precision']:.3f}    "
            f"{metrics['gate_downgrade_rate']:.3f}     {p50:5.1f}/{p95:5.1f}   "
            f"${metrics['cost_usd']:.6f}  {metrics['no_verdict']}"
        )
    aggregate = report["aggregate"]
    print(f"\nAggregate (mean, min-max over {report['runs']} runs)")
    for label, key, digits in (
        ("accuracy", "accuracy", 3),
        ("macro F1", "macro_f1", 3),
        ("misleadingness recall", "misleadingness_recall", 3),
        ("gate downgrade rate", "gate_downgrade_rate", 3),
        ("cost (USD)", "cost_usd", 6),
    ):
        if key in aggregate:
            entry = aggregate[key]
            print(
                f"  {label}: {entry['mean']:.{digits}f} "
                f"({entry['min']:.{digits}f}-{entry['max']:.{digits}f})"
            )
    for label, key in (
        ("latency p50 (s)", "latency_p50_ms"),
        ("latency p95 (s)", "latency_p95_ms"),
    ):
        if key in aggregate:
            entry = aggregate[key]
            print(
                f"  {label}: {entry['mean'] / 1000:.1f} "
                f"({entry['min'] / 1000:.1f}-{entry['max'] / 1000:.1f})"
            )
    if "cache_hit_rate" in aggregate:
        entry = aggregate["cache_hit_rate"]
        print(f"  cache hit rate: {entry['mean']:.3f} ({entry['min']:.3f}-{entry['max']:.3f})")
    print("  per-verdict means (support, precision, recall, f1)")
    for verdict in VERDICTS:
        row = aggregate["per_class"][verdict]
        print(
            f"    {verdict:22} {round(row['support']['mean']):>4}  "
            f"{row['precision']['mean']:.3f}  {row['recall']['mean']:.3f}  "
            f"{row['f1']['mean']:.3f}"
        )
    for label, verdict, field in (
        ("true_but_misleading precision", "true_but_misleading", "precision"),
        ("true_but_misleading recall", "true_but_misleading", "recall"),
        ("partially_false precision", "partially_false", "precision"),
        ("partially_false recall", "partially_false", "recall"),
    ):
        entry = aggregate["per_class"][verdict][field]
        print(f"  {label}: {entry['mean']:.3f} ({entry['min']:.3f}-{entry['max']:.3f})")
    qualities = sorted(
        {
            quality
            for metrics in report["per_run"]
            for quality in metrics.get("gate_min_qualities") or []
        }
    )
    print(f"  gate min quality: {', '.join(qualities) or 'none recorded'}")
    if any(quality != "B" for quality in qualities):
        print(
            "  WARNING: a run used a gate minimum other than the baseline's B; it is "
            "not comparable with the baseline"
        )
    narrative = aggregate.get("narrative")
    if narrative:
        print(
            "  narrative pattern/layer/context: "
            f"{narrative['pattern_hit_rate']['mean']:.3f} / "
            f"{narrative['layer_hit_rate']['mean']:.3f} / "
            f"{narrative['missing_context_coverage']['mean']:.3f} (mean over runs)"
        )
    _print_confusion_matrix(report["confusion_matrix"], run_count=report["runs"])
    _print_flag_results(report["per_flag"], run_count=report["runs"])
    _print_case_stability(report["cases"], run_count=report["runs"])


def main() -> None:
    parser = argparse.ArgumentParser(description="Fact Spreader labelled evaluation")
    parser.add_argument("--set", default="../tests/eval/claims.jsonl", help="labelled JSONL set")
    parser.add_argument(
        "--predictions",
        nargs="+",
        default=list(DEFAULT_BASELINE_RUNS),
        help="predictions JSONL file(s), one file per run; default: the three baseline-B runs",
    )
    parser.add_argument(
        "--live", action="store_true", help="run real checks and record predictions"
    )
    parser.add_argument(
        "--fast", action="store_true", help="use fast mode instead of the full pipeline"
    )
    parser.add_argument("--limit", type=int, default=0, help="score only the first N cases")
    parser.add_argument("--concurrency", type=int, default=4, help="parallel checks in live mode")
    parser.add_argument("--fresh", action="store_true", help="ignore an existing predictions file")
    parser.add_argument("--timeout", type=float, default=240.0, help="per-check timeout in seconds")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--api-key-file", default="../.local/api-key")
    parser.add_argument(
        "--out",
        default=None,
        help="where --live writes predictions (required with --live)",
    )
    parser.add_argument("--check-only", action="store_true", help="validate the set and exit")
    args = parser.parse_args()

    cases = load_cases(Path(args.set))
    coverage = check_coverage(cases)
    if args.check_only:
        print(json.dumps(coverage, indent=2))
        return

    if args.live:
        key_path = Path(args.api_key_file)
        if not key_path.exists():
            _fail(f"API key file {key_path} does not exist")
        api_key = key_path.read_text(encoding="utf-8").strip()
        if not api_key.startswith("fc_live_"):
            _fail("the API key file does not contain an fc_live_ key")
        if not args.out:
            _fail("--live requires --out; experiment predictions must not overwrite the baseline")
        out = Path(args.out)
        predictions = run_live(
            cases,
            base_url=args.base_url,
            api_key=api_key,
            fast=args.fast,
            limit=args.limit,
            budget_seconds=args.timeout,
            out=out,
            concurrency=args.concurrency,
            fresh=args.fresh,
        )
        metrics = score(cases, predictions)
        _print_report(metrics, coverage, cases=cases, predictions=predictions)
        return
    run_paths = [Path(value) for value in args.predictions]
    runs = [load_predictions(path) for path in run_paths]
    if len(runs) == 1:
        metrics = score(cases, runs[0])
        _print_report(metrics, coverage, cases=cases, predictions=runs[0])
        return
    report = score_runs(cases, runs)
    _print_multirun_report(report, coverage, [str(path) for path in run_paths])


if __name__ == "__main__":
    main()
