#!/usr/bin/env python3
"""Export a stored Fact Spreader check result for the promo film.

Reads one result from the local Postgres through docker compose and writes a
normalised src/data/result.json next to the scenes. No secret is printed.

Usage:
    python3 scripts/export_result.py <result_id>
    python3 scripts/export_result.py --latest-climate

The second form picks the most recent completed result whose input contains
"Klima" or "climate".
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

PROMO = Path(__file__).resolve().parents[1]
REPO = PROMO.parent


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def psql(sql: str) -> str:
    env = read_env(REPO / ".env")
    command = [
        "docker", "compose", "exec", "-T", "postgres",
        "psql", "-U", env["POSTGRES_USER"], "-d", env["POSTGRES_DB"],
        "-At", "-c", sql,
    ]
    return subprocess.run(
        command, cwd=REPO, check=True, capture_output=True, text=True
    ).stdout.strip()


def resolve_result_id(args: argparse.Namespace) -> str:
    if args.result_id:
        return args.result_id
    sql = (
        "select id from results where status = 'complete' and deleted = false "
        "and (input->>'text' ilike '%klima%' or input->>'text' ilike '%climate%') "
        "order by created_at desc limit 1;"
    )
    found = psql(sql)
    if not found:
        sys.exit("no completed climate result found; pass --result-id")
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("result_id", nargs="?")
    parser.add_argument("--latest-climate", action="store_true")
    parser.add_argument("--out", help="output JSON path (default: src/data/result.json)")
    args = parser.parse_args()
    result_id = resolve_result_id(args)

    raw = psql(
        "select jsonb_pretty(to_jsonb(r) - 'renderings') from results r "
        f"where id = '{result_id}';"
    )
    data = json.loads(raw)

    statements = []
    for s in data["statements"]:
        statements.append({
            "id": s.get("id"),
            "text": s.get("text"),
            "kind": s.get("kind"),
            "layer": s.get("layer"),
            "verdict": s.get("verdict"),
            "span": s.get("span"),
            "evidenceLinks": [
                {"evidenceId": link.get("evidence_id"), "stance": link.get("stance")}
                for link in s.get("evidence_links", [])
            ],
        })

    evidence = []
    for e in data["evidence"]:
        provenance = e.get("provenance") or {}
        evidence.append({
            "id": e.get("id"),
            "publisher": provenance.get("publisher"),
            "title": provenance.get("title"),
            "url": provenance.get("url"),
            "publicationDate": provenance.get("publication_date"),
            "sourceQuality": provenance.get("source_quality"),
            "authors": provenance.get("authors") or [],
            "license": provenance.get("license"),
            "tier": e.get("evidence_tier"),
        })

    normalized = {
        "resultId": data["id"],
        "createdAt": data["created_at"],
        "claim": (data.get("input") or {}).get("text"),
        "language": data.get("detected_language"),
        "responseLanguage": data.get("response_language"),
        "overallVerdict": data.get("overall_verdict"),
        "overallExplanation": data.get("overall_explanation"),
        "statements": statements,
        "evidenceCount": len(evidence),
        "evidence": evidence,
    }

    out = Path(args.out) if args.out else PROMO / "src" / "data" / "result.json"
    out.write_text(json.dumps(normalized, ensure_ascii=False, indent=2) + "\n")
    print(f"wrote {out.relative_to(REPO)} from {result_id}")
    print("overall:", normalized["overallVerdict"])
    for s in statements:
        print(" statement:", s["verdict"], "|", s["text"])


if __name__ == "__main__":
    main()
