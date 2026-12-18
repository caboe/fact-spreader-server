#!/usr/bin/env python3
"""Export the recorded evaluation metrics for the A5 scene.

Replays two sets of committed prediction runs with the repository's offline scorer:
Baseline B (before optimization, 2026-12-16) and Baseline C (after optimization,
2026-12-17). The film never carries hand-typed metrics; the JSON is generated from the
actual `make eval-recorded` output.

By default the eval repository is the parent of `promo/`; when the promo worktree does
not carry the prediction files, pass `--eval-repo` pointing at the checkout that has
them (for example the main worktree on feat/eval-improvement).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

PROMO = Path(__file__).resolve().parents[1]
REPO = PROMO.parent
BEFORE_DEFAULT = [f"tests/eval/predictions.baseline-2026-12-16-run{i}.jsonl" for i in (1, 2, 3)]
AFTER_DEFAULT = [f"tests/eval/predictions.baseline-2026-12-17-run{i}.jsonl" for i in (1, 2, 3)]


def _prediction_args(eval_repo: Path, paths: list[str]) -> list[str]:
    """Paths passed to the make target, which runs inside the backend directory."""
    backend = eval_repo / "backend"
    result: list[str] = []
    for raw in paths:
        path = Path(raw)
        resolved = path if path.is_absolute() else (eval_repo / path)
        result.append(os.path.relpath(resolved, backend))
    return result


def replay(eval_repo: Path, predictions: list[str]) -> str:
    env = os.environ.copy()
    env["EVAL_PREDICTIONS"] = " ".join(_prediction_args(eval_repo, predictions))
    out = subprocess.run(
        ["make", "eval-recorded"], cwd=eval_repo, check=True,
        capture_output=True, text=True, env=env,
    ).stdout
    return out


def parse_run(out: str) -> dict:
    def num(pattern: str) -> float:
        match = re.search(pattern, out)
        if not match:
            raise SystemExit(f"metric not found: {pattern}")
        return float(match.group(1))

    cases_match = re.search(r"cases: (\d+)", out)
    cost_match = re.search(r"cost \(USD\): ([0-9.]+)", out)
    if not cases_match or not cost_match:
        raise SystemExit("cases or cost not found")
    cases = int(cases_match.group(1))
    cost = float(cost_match.group(1))

    verdicts = []
    in_means = False
    for line in out.splitlines():
        if "per-verdict means" in line:
            in_means = True
            continue
        if in_means:
            m = re.match(
                r"^\s+(true_but_misleading|partially_false|insufficient_evidence|"
                r"not_checkable|contested|true|false)\s+(\d+)\s+([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)",
                line,
            )
            if m:
                verdicts.append({
                    "verdict": m.group(1),
                    "support": int(m.group(2)),
                    "precision": float(m.group(3)),
                    "recall": float(m.group(4)),
                    "f1": float(m.group(5)),
                })
            elif verdicts:
                break

    stable = 0
    for line in out.splitlines():
        m = re.match(r"^\s+(claim-\S+)\s+.*?\s+(\d+)/(\d+)\s+\d+/\d+\s+\d+/\d+\s*$", line)
        if m and m.group(2) == m.group(3):
            stable += 1

    runs = len(re.findall(r"^\s+\d+\.\s+\.\./", out, flags=re.M))
    return {
        "cases": cases,
        "runs": runs,
        "accuracy": num(r"accuracy: ([0-9.]+)"),
        "macroF1": num(r"macro F1: ([0-9.]+)"),
        "tbmRecall": num(r"misleadingness recall: ([0-9.]+)"),
        "tbmPrecision": num(r"true_but_misleading precision: ([0-9.]+)"),
        "gateDowngradeRate": num(r"gate downgrade rate: ([0-9.]+)"),
        "stableCorrectCases": stable,
        "costPerRunUsd": round(cost, 6),
        "costPerCheckUsd": round(cost / cases, 7),
        "verdicts": verdicts,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--eval-repo", default=str(REPO))
    parser.add_argument("--before", nargs="+", default=BEFORE_DEFAULT)
    parser.add_argument("--after", nargs="+", default=AFTER_DEFAULT)
    args = parser.parse_args()
    eval_repo = Path(args.eval_repo).resolve()

    before = parse_run(replay(eval_repo, args.before))
    after = parse_run(replay(eval_repo, args.after))
    if before["cases"] != after["cases"]:
        raise SystemExit("before/after case counts differ")
    if before["runs"] != 3 or after["runs"] != 3:
        raise SystemExit(f"expected three runs per configuration, got {before['runs']}/{after['runs']}")

    data = {
        "cases": after["cases"],
        "runsPerConfiguration": after["runs"],
        "baseline": {
            "label": "Baseline B",
            "accuracy": before["accuracy"],
            "macroF1": before["macroF1"],
            "tbmRecall": before["tbmRecall"],
            "tbmPrecision": before["tbmPrecision"],
            "gateDowngradeRate": before["gateDowngradeRate"],
            "stableCorrectCases": before["stableCorrectCases"],
            "costPerRunUsd": before["costPerRunUsd"],
            "costPerCheckUsd": before["costPerCheckUsd"],
        },
        "optimized": {
            "label": "Baseline C",
            "accuracy": after["accuracy"],
            "macroF1": after["macroF1"],
            "tbmRecall": after["tbmRecall"],
            "tbmPrecision": after["tbmPrecision"],
            "gateDowngradeRate": after["gateDowngradeRate"],
            "stableCorrectCases": after["stableCorrectCases"],
            "costPerRunUsd": after["costPerRunUsd"],
            "costPerCheckUsd": after["costPerCheckUsd"],
        },
        "verdicts": after["verdicts"],
        "baselineVerdicts": before["verdicts"],
    }
    target = PROMO / "src" / "data" / "metrics.json"
    target.write_text(json.dumps(data, indent=2) + "\n")
    print(f"wrote {target.relative_to(REPO)}: {data['cases']} cases, "
          f"accuracy {before['accuracy']} -> {after['accuracy']}, "
          f"TBM recall {before['tbmRecall']} -> {after['tbmRecall']}, "
          f"stable {before['stableCorrectCases']} -> {after['stableCorrectCases']}")


if __name__ == "__main__":
    main()
