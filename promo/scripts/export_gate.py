#!/usr/bin/env python3
"""Export the real overall_verdict() function for the A4 code scene."""

from __future__ import annotations

import json
import re
from pathlib import Path

PROMO = Path(__file__).resolve().parents[1]
REPO = PROMO.parent
SOURCE = REPO / "backend" / "app" / "pipeline" / "gate.py"


def main() -> None:
    lines = SOURCE.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("def overall_verdict("))
    end = start + 1
    while end < len(lines) and not re.match(r"^(def |class )", lines[end]):
        end += 1
    while end > start and lines[end - 1].strip() == "":
        end -= 1
    code = "\n".join(lines[start:end])
    out = PROMO / "src" / "data" / "gate.json"
    out.write_text(json.dumps({
        "file": "backend/app/pipeline/gate.py",
        "startLine": start + 1,
        "endLine": end,
        "code": code,
    }, indent=2) + "\n")
    print(f"wrote {out.relative_to(REPO)} (lines {start + 1}-{end})")


if __name__ == "__main__":
    main()
