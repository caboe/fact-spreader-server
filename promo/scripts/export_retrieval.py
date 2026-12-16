#!/usr/bin/env python3
"""Export a raw LightRAG retrieval graph for the A3 scene.

Calls POST /v1/retrieval on the local stack with the eval API key and writes the
entities, relationships and approved documents to src/data/retrieval.json.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

PROMO = Path(__file__).resolve().parents[1]
REPO = PROMO.parent
QUERY = "The climate has always changed. So today's warming can't be caused by humans."


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main() -> None:
    env = read_env(REPO / ".env")
    base = env.get("PUBLIC_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    key_file = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / ".local" / "eval-api-key"
    api_key = key_file.read_text().strip()
    body = json.dumps({
        "query": QUERY,
        "mode": "mix",
        "top_k": 12,
        "chunk_top_k": 8,
        "include_graph": True,
    }).encode()
    request = urllib.request.Request(
        f"{base}/v1/retrieval", data=body, method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        raw = json.loads(response.read().decode())

    nodes = {
        e.get("entity_name"): {"id": e.get("entity_name"), "type": e.get("entity_type")}
        for e in raw.get("entities", [])
    }
    edges = [
        {"source": r.get("src_id"), "target": r.get("tgt_id"),
         "keywords": r.get("keywords"), "weight": r.get("weight")}
        for r in raw.get("relationships", [])
    ]
    for edge in edges:
        for endpoint in (edge["source"], edge["target"]):
            if endpoint and endpoint not in nodes:
                nodes[endpoint] = {"id": endpoint, "type": "entity"}

    data = {
        "query": QUERY,
        "tookMs": raw.get("took_ms"),
        "nodes": list(nodes.values()),
        "edges": edges,
        "documents": [
            {
                "publisher": d["document"].get("publisher"),
                "title": d["document"].get("title"),
                "grade": d["document"].get("source_quality"),
                "language": d["document"].get("language"),
                "license": d["document"].get("license"),
            }
            for d in raw.get("documents", [])
        ],
    }
    target = PROMO / "src" / "data" / "retrieval.json"
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(f"wrote {target.relative_to(REPO)}: {len(data['nodes'])} nodes, {len(data['edges'])} edges")


if __name__ == "__main__":
    main()
