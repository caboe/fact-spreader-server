"""Only a submission that never entered the corpus may be deleted (PROTOCOL §8.9).

A duplicate is the normal case: it is a submission the editor keeps next to the document
that already holds the content. Once approval starts the indexing pipeline the row may be
citable, so deleting it would hide the row while LightRAG kept serving its content; that
document must be withdrawn instead.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.services.documents import document_is_deletable


@pytest.mark.parametrize(
    "state",
    ["received", "parsing", "parsed", "warning", "ready", "duplicate", "failed", "rejected"],
)
def test_a_submission_that_did_not_enter_the_corpus_is_deletable(state: str) -> None:
    assert document_is_deletable(SimpleNamespace(state=state, deleted=False)) is True


@pytest.mark.parametrize("state", ["approved", "indexing", "indexed", "withdrawn"])
def test_a_document_that_entered_the_corpus_must_be_withdrawn_not_deleted(state: str) -> None:
    assert document_is_deletable(SimpleNamespace(state=state, deleted=False)) is False


def test_an_already_deleted_document_is_not_deletable_again() -> None:
    assert document_is_deletable(SimpleNamespace(state="duplicate", deleted=True)) is False
