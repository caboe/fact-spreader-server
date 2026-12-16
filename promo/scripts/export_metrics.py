#!/usr/bin/env python3
"""Export the recorded evaluation metrics for the A5 scene.

Runs the offline evaluation replay (make eval-recorded) and writes the numbers it
prints to src/data/metrics.json. The film never carries hand-typed metrics.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

PROMO = Path(__file__).resolve().parents[1]
REPO = PROMO.parent


def main() -> None:
    out = subprocess.run(
        ["make", "eval-recorded"], cwd=REPO, check=True,
        capture_output=True, text=True,
    ).stdout

    def num(pattern: str) -> float:
        match = re.search(pattern, out)
        if not match:
            raise SystemExit(f"metric not found: {pattern}")
        return float(match.group(1))

    costs = re.search(r"cost: \$([0-9.]+) \(\$([0-9.]+)/check\)", out)
    cases = re.search(r"cases: (\d+)", out)
    if not cases or not costs:
        raise SystemExit("cases or cost not found")

    verdicts = []
    for line in out.splitlines():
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

    data = {
        "cases": int(cases.group(1)),
        "accuracy": num(r"accuracy: ([0-9.]+)"),
        "macroF1": num(r"macro F1: ([0-9.]+)"),
        "misleadingnessRecall": num(r"misleadingness recall: ([0-9.]+)"),
        "gateDowngradeRate": num(r"gate downgrade rate: ([0-9.]+)"),
        "costTotalUsd": float(costs.group(1)),
        "costPerCheckUsd": float(costs.group(2)),
        "verdicts": verdicts,
    }
    target = PROMO / "src" / "data" / "metrics.json"
    target.write_text(json.dumps(data, indent=2) + "\n")
    print(f"wrote {target.relative_to(REPO)}: {data['cases']} cases, accuracy {data['accuracy']}")


if __name__ == "__main__":
    main()
