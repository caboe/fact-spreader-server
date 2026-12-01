"""The live smoke refuses a corpus it was not calibrated against.

The canonical claim is labelled against ``tests/fixtures/corpus``. Running it against the
imported dpa corpus produced a different verdict and looked like a pipeline regression; the
guard makes that misuse fail before any model call.
"""

from __future__ import annotations

from app.tools.smoke import FIXTURE_CORPUS_DOCUMENTS, _corpus_is_calibrated


def test_the_smoke_accepts_the_fixture_corpus_size() -> None:
    assert _corpus_is_calibrated(FIXTURE_CORPUS_DOCUMENTS)


def test_the_smoke_accepts_headroom_for_one_temporary_fixture() -> None:
    assert _corpus_is_calibrated(FIXTURE_CORPUS_DOCUMENTS + 1)


def test_the_smoke_refuses_a_production_sized_corpus() -> None:
    assert not _corpus_is_calibrated(657)
