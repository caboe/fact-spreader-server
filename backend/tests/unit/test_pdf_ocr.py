# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vision OCR fallback for scan-only PDFs (PURPOSE §3.10, PROTOCOL §8)."""

from __future__ import annotations

from io import BytesIO
from typing import Any

import pytest
from app.core.config import Settings
from app.llm.client import LLMUsage
from app.services.pdf_ocr import (
    PdfOcr,
    merge_ocr_extraction,
    ocr_scanned_pdf,
    pdf_page_texts,
    textless_page_numbers,
)
from PIL import Image, ImageDraw


def _scan_pdf(*pages: str) -> bytes:
    images = []
    for text in pages:
        image = Image.new("RGB", (800, 600), "white")
        ImageDraw.Draw(image).text((40, 40), text, fill="black")
        images.append(image)
    buffer = BytesIO()
    images[0].save(
        buffer,
        format="PDF",
        resolution=150,
        save_all=True,
        append_images=images[1:],
    )
    return buffer.getvalue()


class FakeVision:
    def __init__(self) -> None:
        self.calls = 0

    async def chat_structured(self, **kwargs: Any) -> tuple[Any, LLMUsage]:
        self.calls += 1
        return kwargs["output_model"](text=f"transcribed page {self.calls}"), LLMUsage()


def _settings(**overrides: Any) -> Settings:
    return Settings(pdf_ocr_enabled=True, vision_enabled=True, **overrides)


def test_textless_pages_are_detected_by_character_count() -> None:
    assert textless_page_numbers(["", "  \n ", "x" * 200]) == [1, 2]
    assert textless_page_numbers(["x" * 199]) == [1]
    assert textless_page_numbers(["x" * 200]) == []


def test_pdf_page_texts_returns_one_entry_per_page() -> None:
    assert pdf_page_texts(_scan_pdf("first", "second")) == ["", ""]


@pytest.mark.asyncio
async def test_ocr_transcribes_each_scanned_page_in_order() -> None:
    fake = FakeVision()
    result = await ocr_scanned_pdf(
        _scan_pdf("first", "second"),
        settings=_settings(),
        llm=fake,
    )

    assert fake.calls == 2
    assert result.pages == [1, 2]
    assert result.detected_pages == [1, 2]
    assert result.truncated is False
    assert "## Page 1 (OCR)" in result.text
    assert "## Page 2 (OCR)" in result.text
    assert result.text.index("transcribed page 1") < result.text.index("transcribed page 2")


@pytest.mark.asyncio
async def test_ocr_stops_at_the_page_cap_and_reports_truncation() -> None:
    fake = FakeVision()
    result = await ocr_scanned_pdf(
        _scan_pdf("one", "two", "three"),
        settings=_settings(pdf_ocr_max_pages=2),
        llm=fake,
    )

    assert fake.calls == 2
    assert result.pages == [1, 2]
    assert result.detected_pages == [1, 2, 3]
    assert result.truncated is True


@pytest.mark.asyncio
async def test_a_mixed_document_is_not_treated_as_a_scan() -> None:
    fake = FakeVision()
    data = _scan_pdf("one", "two", "three", "four", "five")
    # Five pages, two digital-looking pages: below the 80% scan threshold.
    result = await ocr_scanned_pdf(
        data,
        settings=_settings(),
        llm=fake,
        page_texts=["digital " * 100, "also digital " * 100, "", "", ""],
    )

    assert fake.calls == 0
    assert result.pages == []


@pytest.mark.asyncio
async def test_disabled_ocr_makes_no_vision_call() -> None:
    fake = FakeVision()
    result = await ocr_scanned_pdf(
        _scan_pdf("one"),
        settings=Settings(pdf_ocr_enabled=False, vision_enabled=True),
        llm=fake,
    )

    assert fake.calls == 0
    assert result.pages == []


def test_merge_keeps_the_parser_engine_and_adds_ocr_provenance() -> None:
    ocr = PdfOcr(text="text", pages=[1, 2], detected_pages=[1, 2], truncated=True)
    merged = merge_ocr_extraction({"engine": "pypdf", "tables": 1}, ocr)

    assert merged["engine"] == "pypdf+vision-ocr"
    assert merged["fallback"] is True
    assert merged["ocr_pages"] == 2
    assert merged["ocr_truncated"] is True
    assert merged["tables"] == 1


@pytest.mark.asyncio
async def test_parse_pdf_assets_uses_ocr_instead_of_figure_descriptions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import documents

    async def fake_ocr(*_args: Any, **_kwargs: Any) -> PdfOcr:
        return PdfOcr(
            text="## Page 1 (OCR)\n\nTranscribed body.",
            pages=[1],
            detected_pages=[1],
        )

    async def unexpected_vision(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a transcribed page must not also be described as a figure")

    monkeypatch.setattr(documents, "ocr_scanned_pdf", fake_ocr)
    monkeypatch.setattr(documents, "extract_image_text", unexpected_vision)

    tables, figures, sections, pages, ocr = await documents.parse_pdf_assets(
        _scan_pdf("scanned body"),
        settings=_settings(),
        user_id=None,
    )

    assert tables == ""
    assert figures == []
    assert sections == ["## Page 1 (OCR)\n\nTranscribed body."]
    assert pages == 1
    assert ocr is not None


def test_ocr_warning_is_visible_and_reports_truncation() -> None:
    from app.services.documents import _ocr_warning

    warning = _ocr_warning({"ocr_pages": 3, "ocr_truncated": True, "engine": "pypdf+vision-ocr"})
    assert warning is not None
    assert warning.code == "ocr_transcription"
    assert "3 scanned page" in warning.message
    assert "page cap" in warning.message
    assert _ocr_warning({"engine": "pypdf"}) is None


def test_document_estimate_counts_ocr_pages_and_real_page_count() -> None:
    from app.services.documents import _estimate

    estimate = _estimate("short text", [], page_count=20, ocr_pages=5)

    assert estimate.pages == 20
    assert estimate.vision_calls == 5
    assert estimate.estimated_usd == pytest.approx(5 * 0.003 + 20 * 0.0001)
