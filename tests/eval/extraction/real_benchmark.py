# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run the extraction comparison on the cached climate corpus.

The manifest contains URLs, hashes and expected key phrases; the raw HTML/PDF files are
cached under .local/extraction-corpus and are never committed. No network call and no model
call is made. Run with the optional benchmark dependencies on PYTHONPATH:

    PYTHONPATH="$PWD/.local/bench-deps:$PWD/backend" \
        backend/.venv/bin/python tests/eval/extraction/real_benchmark.py
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import statistics
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import Settings  # noqa: E402
from app.services.documents import extract_pdf_tables, url_document_content  # noqa: E402
from app.services.input_reader import (  # noqa: E402
    FetchedDocument,
    _extract_html,
    _extract_pdf,
)

MANIFEST = Path(__file__).with_name("climate.yaml")
CACHE_ROOT = ROOT / ".local" / "extraction-corpus"


def _normalise(text: str) -> str:
    return " ".join(text.replace("\xa0", " ").split())


def _coverage(text: str, needles: list[str]) -> float:
    if not needles:
        return 0.0
    actual = _normalise(text).casefold()
    return sum(_normalise(needle).casefold() in actual for needle in needles) / len(needles)


def _fold(text: str) -> str:
    """Fold accents and spaces so OCR line breaking does not decide the score."""
    decomposed = unicodedata.normalize("NFKD", text)
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9%°]", "", without_accents.casefold())


def _compact_coverage(text: str, needles: list[str]) -> float:
    if not needles:
        return 0.0
    actual = _fold(text)
    return sum(_fold(needle) in actual for needle in needles) / len(needles)


def _heading_count(text: str) -> int:
    return len(re.findall(r"(?m)^#{1,6}\s+\S", text))


def _list_count(text: str) -> int:
    return len(re.findall(r"(?m)^\s*[-*+]\s+\S", text))


def _table_markdown(text: str) -> bool:
    return bool(re.search(r"(?m)^\|.*\|$", text) and re.search(r"(?m)^\|[- |]+\|$", text))


def _levenshtein(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for row, left_char in enumerate(left, start=1):
        current = [row]
        for column, right_char in enumerate(right, start=1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[column] + 1,
                    previous[column - 1] + (left_char != right_char),
                )
            )
        previous = current
    return previous[-1]


def _cer(expected: str, actual: str, limit: int = 1000) -> float:
    expected = _fold(expected)[:limit]
    actual = _fold(actual)[:limit]
    if not expected:
        return 0.0
    return _levenshtein(expected, actual) / len(expected)


def _timed_median(function: Any, iterations: int = 3) -> tuple[Any, float]:
    function()
    times: list[float] = []
    value: Any = None
    for _ in range(iterations):
        started = time.perf_counter()
        value = function()
        times.append((time.perf_counter() - started) * 1000)
    return value, round(statistics.median(times), 2)


def _load_document(doc: dict[str, Any]) -> tuple[Path, bytes]:
    path = CACHE_ROOT / str(doc["cache"])
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != doc["sha256"]:
        raise SystemExit(f"{doc['id']}: cache hash changed; re-fetch or update the manifest")
    return path, data


def _html_result(doc: dict[str, Any]) -> dict[str, Any]:
    _path, data = _load_document(doc)
    legacy, title = _extract_html(data, Settings())
    candidate, _ = _extract_html(data, Settings(html_main_content_enabled=True))
    legacy, legacy_ms = _timed_median(lambda: _extract_html(data, Settings())[0])
    candidate, candidate_ms = _timed_median(
        lambda: _extract_html(data, Settings(html_main_content_enabled=True))[0]
    )
    return {
        "id": doc["id"],
        "language": doc["language"],
        "source": doc["source"],
        "title": title,
        "baseline": {
            "chars": len(legacy),
            "article_coverage": _coverage(legacy, doc["expected_article"]),
            "boilerplate_hits": sum(
                _normalise(marker).casefold() in _normalise(legacy).casefold()
                for marker in doc["expected_boilerplate"]
            ),
            "headings": _heading_count(legacy),
            "list_items": _list_count(legacy),
            "table_markdown": _table_markdown(legacy),
            "runtime_ms": legacy_ms,
        },
        "candidate": {
            "chars": len(candidate),
            "article_coverage": _coverage(candidate, doc["expected_article"]),
            "boilerplate_hits": sum(
                _normalise(marker).casefold() in _normalise(candidate).casefold()
                for marker in doc["expected_boilerplate"]
            ),
            "headings": _heading_count(candidate),
            "list_items": _list_count(candidate),
            "table_markdown": _table_markdown(candidate),
            "runtime_ms": candidate_ms,
        },
        "fallback": candidate.strip() == legacy.strip(),
    }


def _pdf_result(doc: dict[str, Any]) -> dict[str, Any]:
    _path, data = _load_document(doc)
    text = _extract_pdf(data)
    page = FetchedDocument(
        url=str(doc["url"]),
        text=text,
        title=str(doc["id"]),
        content_type="application/pdf",
        size_bytes=len(data),
        raw_bytes=data,
    )
    settings = Settings(url_pdf_tables_enabled=True)
    _, media_type = asyncio.run(url_document_content(page, settings=settings))
    _tables = extract_pdf_tables(data)
    baseline_text, baseline_ms = _timed_median(lambda: _extract_pdf(data))
    candidate_text, candidate_ms = _timed_median(
        lambda: asyncio.run(url_document_content(page, settings=settings))[0]
    )
    return {
        "id": doc["id"],
        "language": doc["language"],
        "source": doc["source"],
        "baseline": {
            "chars": len(baseline_text),
            "table_markdown": _table_markdown(baseline_text),
            "table_coverage": _coverage(baseline_text, doc.get("expected_table", [])),
            "runtime_ms": baseline_ms,
        },
        "candidate": {
            "chars": len(candidate_text),
            "media_type": media_type,
            "table_markdown": _table_markdown(candidate_text),
            "table_coverage": _coverage(candidate_text, doc.get("expected_table", [])),
            "table_chars": len(_tables),
            "runtime_ms": candidate_ms,
        },
    }


def _scan_result(doc: dict[str, Any], ocr_engine: Any, numpy: Any) -> dict[str, Any]:
    _scan_path, scan_data = _load_document(doc)
    source_path = CACHE_ROOT / "pdf" / str(doc["source_pdf"])
    from pypdf import PdfReader  # local import keeps the baseline dependency explicit

    source_page = PdfReader(str(source_path)).pages[int(doc["source_page"]) - 1]
    expected = " ".join((source_page.extract_text() or "").split())
    baseline, baseline_ms = _timed_median(lambda: _extract_pdf(scan_data))

    import pypdfium2 as pdfium  # type: ignore[import-untyped]

    render_started = time.perf_counter()
    document = pdfium.PdfDocument(str(_scan_path))
    image = document[0].render(scale=2.5).to_pil().convert("RGB")
    render_ms = round((time.perf_counter() - render_started) * 1000, 2)
    ocr_engine(numpy.array(image))
    times: list[float] = []
    result: Any = None
    for _ in range(2):
        started = time.perf_counter()
        result, _elapsed = ocr_engine(numpy.array(image))
        times.append((time.perf_counter() - started) * 1000)
    ocr_text = "\n".join(line[1] for line in (result or []))
    return {
        "id": doc["id"],
        "language": doc["language"],
        "source": doc["source"],
        "baseline": {
            "chars": len(baseline),
            "success": bool(baseline.strip()),
            "runtime_ms": baseline_ms,
        },
        "ocr": {
            "chars": len(ocr_text),
            "coverage_compact": _compact_coverage(ocr_text, doc["expected_article"]),
            "cer_first_1000": round(_cer(expected, ocr_text), 4),
            "render_ms": render_ms,
            "inference_ms": round(statistics.median(times), 2),
            "text": ocr_text[:500],
        },
    }


def _summary(
    html: list[dict[str, Any]], pdfs: list[dict[str, Any]], scans: list[dict[str, Any]]
) -> dict[str, Any]:
    def mean(values: list[float]) -> float:
        return round(statistics.mean(values), 4) if values else 0.0

    return {
        "html": {
            "documents": len(html),
            "baseline_article_coverage_mean": mean(
                [item["baseline"]["article_coverage"] for item in html]
            ),
            "candidate_article_coverage_mean": mean(
                [item["candidate"]["article_coverage"] for item in html]
            ),
            "baseline_boilerplate_hits": sum(item["baseline"]["boilerplate_hits"] for item in html),
            "candidate_boilerplate_hits": sum(
                item["candidate"]["boilerplate_hits"] for item in html
            ),
            "candidate_headings": sum(item["candidate"]["headings"] for item in html),
            "baseline_headings": sum(item["baseline"]["headings"] for item in html),
            "fallbacks": sum(bool(item["fallback"]) for item in html),
            "mean_baseline_ms": mean([item["baseline"]["runtime_ms"] for item in html]),
            "mean_candidate_ms": mean([item["candidate"]["runtime_ms"] for item in html]),
        },
        "pdf": {
            "documents": len(pdfs),
            "baseline_table_markdown": sum(
                bool(item["baseline"]["table_markdown"]) for item in pdfs
            ),
            "candidate_table_markdown": sum(
                bool(item["candidate"]["table_markdown"]) for item in pdfs
            ),
            "baseline_table_coverage_mean": mean(
                [item["baseline"]["table_coverage"] for item in pdfs]
            ),
            "candidate_table_coverage_mean": mean(
                [item["candidate"]["table_coverage"] for item in pdfs]
            ),
            "mean_baseline_ms": mean([item["baseline"]["runtime_ms"] for item in pdfs]),
            "mean_candidate_ms": mean([item["candidate"]["runtime_ms"] for item in pdfs]),
        },
        "scan": {
            "documents": len(scans),
            "baseline_success": sum(bool(item["baseline"]["success"]) for item in scans),
            "ocr_coverage_compact_mean": mean([item["ocr"]["coverage_compact"] for item in scans]),
            "ocr_cer_mean": mean([item["ocr"]["cer_first_1000"] for item in scans]),
            "mean_inference_ms": mean([item["ocr"]["inference_ms"] for item in scans]),
        },
    }


def main() -> None:
    manifest = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    docs = manifest["documents"]
    html_docs = [doc for doc in docs if doc["kind"] == "html"]
    pdf_docs = [doc for doc in docs if doc["kind"] == "pdf"]
    scan_docs = [doc for doc in docs if doc["kind"] == "scan"]

    results: dict[str, Any] = {
        "manifest": str(MANIFEST.relative_to(ROOT)),
        "fixture_kind": "real cached documents; internal evaluation only",
        "html": [_html_result(doc) for doc in html_docs],
        "pdf": [_pdf_result(doc) for doc in pdf_docs],
    }

    rapidocr = None
    numpy = None
    try:
        import numpy as _numpy  # type: ignore[import-untyped]
        from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-untyped]

        rapidocr = RapidOCR()
        numpy = _numpy
    except ImportError:
        results["scan"] = [{"skipped": "rapidocr_onnxruntime or numpy is not installed"}]
    else:
        results["scan"] = [_scan_result(doc, rapidocr, numpy) for doc in scan_docs]

    results["summary"] = _summary(results["html"], results["pdf"], results["scan"])
    output = ROOT / ".local" / "climate-extraction-benchmark.json"
    output.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(results["summary"], indent=2, ensure_ascii=False))
    print(f"\nwrote {output}")


if __name__ == "__main__":
    main()
