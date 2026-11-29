"""HTML and URL-PDF tables become Markdown in the shared reader (IMPLEMENT Phase 4)."""

from __future__ import annotations

import asyncio

import pytest
from app.core.config import Settings
from app.services import documents as documents_service
from app.services.input_reader import FetchedDocument, read_file_bytes


def test_an_html_table_becomes_a_markdown_table() -> None:
    html = (
        b"<html><head><title>Table page</title></head><body>"
        b"<p>Introduction.</p>"
        b"<table><tr><th>Year</th><th>Rate</th></tr>"
        b"<tr><td>2024</td><td>5,200</td></tr></table></body></html>"
    )
    text, title = read_file_bytes(
        filename="table.html", content_type="text/html", data=html, settings=Settings()
    )
    assert title == "Table page"
    assert "Introduction." in text
    assert "| Year | Rate |" in text
    assert "| --- | --- |" in text
    assert "| 2024 | 5,200 |" in text


def test_the_html_main_content_flag_applies_to_uploaded_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html = b"<html><head><title>Upload</title></head><body><p>Legacy body.</p></body></html>"
    sentinel = "# Main content\n\n" + "x" * 200
    monkeypatch.setattr(
        "app.services.input_reader._main_content_markdown", lambda _content: sentinel
    )
    text, _title = read_file_bytes(
        filename="page.html",
        content_type="text/html",
        data=html,
        settings=Settings(html_main_content_enabled=True),
    )
    assert sentinel in text


def _pdf_page() -> FetchedDocument:
    return FetchedDocument(
        url="https://example.org/report.pdf",
        text="Regional rent report.",
        title="Regional rent report",
        content_type="application/pdf",
        size_bytes=20,
        raw_bytes=b"%PDF-1.7 tiny fixture",
    )


def test_url_pdf_tables_are_added_when_the_flag_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        documents_service,
        "extract_pdf_tables",
        lambda _data: "| Year | Rate |\n| --- | --- |\n| 2024 | 5,200 |",
    )
    text, media_type = asyncio.run(
        documents_service.url_document_content(
            _pdf_page(), settings=Settings(url_pdf_tables_enabled=True)
        )
    )
    assert "Regional rent report." in text
    assert "| Year | Rate |" in text
    assert media_type == "text/markdown"


def test_url_pdf_tables_are_ignored_when_the_flag_is_disabled() -> None:
    text, media_type = asyncio.run(
        documents_service.url_document_content(
            _pdf_page(), settings=Settings(url_pdf_tables_enabled=False)
        )
    )
    assert text == "Regional rent report."
    assert media_type == "application/pdf"


def test_table_rendering_drops_empty_rows_and_columns() -> None:
    table = [
        ["Year", "", "Rate"],
        ["", "", ""],
        ["2024", "", "5,200"],
    ]
    markdown = documents_service._table_markdown(table)
    assert markdown is not None
    assert "| Year | Rate |" in markdown
    assert "| --- | --- |" in markdown
    assert "| 2024 | 5,200 |" in markdown
    assert "|  |" not in markdown


def test_table_rendering_rejects_fragments_and_single_column_blocks() -> None:
    assert documents_service._table_markdown([["only header"]]) is None
    assert documents_service._table_markdown([["A"], ["1"]]) is None
    assert documents_service._table_markdown([["A", "B"]]) is None
    assert documents_service._table_markdown([["", " "], [" ", ""]]) is None


def test_table_rendering_escapes_pipes() -> None:
    markdown = documents_service._table_markdown([["A|B", "C"], ["1", "2"]])
    assert markdown is not None
    assert "A\\|B" in markdown
