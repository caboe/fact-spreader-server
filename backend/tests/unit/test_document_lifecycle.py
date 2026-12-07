"""The document lifecycle rules that decide what may enter the corpus.

Only a submission that never entered the corpus may be deleted (PROTOCOL §8.9). A duplicate
is the normal case: it is a submission the editor keeps next to the document that already
holds the content. Once approval starts the indexing pipeline the row may be citable, so
deleting it would hide the row while LightRAG kept serving its content; that document must
be withdrawn instead.

The index-job guards are the second half: a queued ``document_index`` job outlives the
approval it was queued for (rejection, withdrawal, tombstone, deletion, peer upgrade), so
the run itself must re-check the approval before it inserts into LightRAG (H6, hard
invariant 5).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.services.documents import (
    document_is_deletable,
    index_job_abort_reason,
    index_job_lost_approval_reason,
)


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


def test_a_queued_index_job_may_insert_an_approved_document() -> None:
    """Regression for H6: an approved document keeps its queued index job valid."""
    assert (
        index_job_abort_reason(deleted=False, state="approved", document_version=3, job_version=3)
        is None
    )


def test_a_reindex_job_without_a_version_accepts_the_current_approved_version() -> None:
    """The explicit re-index flow queues jobs without a version; state is the guard."""
    assert (
        index_job_abort_reason(
            deleted=False, state="approved", document_version=7, job_version=None
        )
        is None
    )


@pytest.mark.parametrize(
    "state",
    [
        "received",
        "parsed",
        "warning",
        "ready",
        "duplicate",
        "failed",
        "rejected",
        "withdrawn",
        "indexing",
        "indexed",
    ],
)
def test_a_document_that_is_not_approved_is_never_indexed(state: str) -> None:
    """Regression for H6: rejection, withdrawal and tombstones must not be indexed."""
    assert (
        index_job_abort_reason(deleted=False, state=state, document_version=1, job_version=1)
        == "document_not_approved"
    )


def test_a_deleted_document_is_never_indexed() -> None:
    """Regression for H6: a soft-deleted submission must not reach LightRAG."""
    assert (
        index_job_abort_reason(deleted=True, state="approved", document_version=1, job_version=1)
        == "document_deleted"
    )


def test_a_job_for_an_older_version_does_not_index_the_newer_one() -> None:
    """Regression for H6: a peer upgrade must not make the unapproved v2 evidence."""
    assert (
        index_job_abort_reason(deleted=False, state="approved", document_version=2, job_version=1)
        == "stale_index_job"
    )


def test_an_insert_that_kept_its_approval_survives_the_post_insert_check() -> None:
    assert (
        index_job_lost_approval_reason(
            deleted=False, state="indexing", document_version=1, job_version=1
        )
        is None
    )


def test_a_withdrawal_during_the_lightrag_wait_removes_the_inserted_source() -> None:
    """Regression for H6: a tombstone must win against an in-flight index job."""
    assert (
        index_job_lost_approval_reason(
            deleted=False, state="withdrawn", document_version=1, job_version=1
        )
        == "document_state_changed"
    )
    assert (
        index_job_lost_approval_reason(
            deleted=True, state="indexing", document_version=1, job_version=1
        )
        == "document_deleted"
    )
    assert (
        index_job_lost_approval_reason(
            deleted=False, state="indexing", document_version=2, job_version=1
        )
        == "stale_index_job"
    )
