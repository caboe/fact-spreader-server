"""The seeded fixture list and the fixture directory must agree.

`seed-fixtures` iterates `DEFAULT_FIXTURES` only, so a markdown file that is missing from
the tuple is silently never indexed. This test prevents that silent gap when a fixture is
added or removed.
"""

from __future__ import annotations

from pathlib import Path

from app.cli import DEFAULT_FIXTURES

CORPUS_DIR = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "corpus"


def test_every_fixture_markdown_file_is_in_the_seed_list() -> None:
    on_disk = {path.stem for path in CORPUS_DIR.glob("*.md")}
    assert set(DEFAULT_FIXTURES) == on_disk
    assert len(DEFAULT_FIXTURES) == len(set(DEFAULT_FIXTURES))
