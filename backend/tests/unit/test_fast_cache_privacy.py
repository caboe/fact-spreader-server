"""Fast-path cache reuse must not leak the cached claim's text (findings M1/M7).

A semantic cache hit can be a *similar* claim, not the same text. The preliminary answer
may reuse the verdict, explanation and corpus evidence of the cached result, but its
statements, spans and argument issues point into the cached input and its moderation flags
belong to that input; none of them may be served for the new claim.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from app.contracts.api import Contradiction, ModerationInfo
from app.db.models import Job as JobRow
from app.db.models import Result
from app.rendering.sample import CLAIM, sample_result
from app.services.checks import result_to_row
from app.services.fast import _from_cached


def _cached_row() -> Result:
    cached = sample_result()
    cached.moderation = ModerationInfo(
        backend="llm_classifier:test",
        flagged=True,
        categories=["discriminatory_generalization"],
        action="flag_only",
    )
    cached.contradictions = [
        Contradiction(
            id="con_test",
            statement_id="S1",
            supporting_evidence=["E1"],
            refuting_evidence=[],
            scope_comparison="Rents rose by 8 percent in 2025.",
            detected_at=datetime.now(UTC),
        )
    ]
    cached.clarification_questions = ["Which rental market do you mean?"]
    return result_to_row(cached, user_id="usr_old")


def _job() -> JobRow:
    return JobRow(
        id="job_new",
        kind="check",
        state="running",
        payload={},
        progress=0.0,
        attempts=0,
        user_id="usr_new",
        created_at=datetime.now(UTC),
    )


def _moderation() -> dict[str, object]:
    return ModerationInfo(flagged=False, categories=[], action="allow").model_dump(mode="json")


def test_a_similar_claim_gets_no_foreign_statements_spans_or_argument_issues() -> None:
    cached = _cached_row()
    preliminary = _from_cached(
        cached,
        job=_job(),
        text="Existing rents barely moved last year.",
        decision_detected="en",
        decision_response="en",
        payload={"moderation": _moderation()},
        similarity=0.91,
    )
    assert preliminary.preliminary is True
    assert preliminary.statements == []
    assert preliminary.argument_issues == []
    assert preliminary.contradictions == []
    assert preliminary.clarification_questions == []
    # The foreign input text must not survive through any served field.
    assert CLAIM not in preliminary.model_dump_json()
    assert "Rents rose by 8 percent" not in preliminary.model_dump_json()
    # Verdict, explanation and corpus evidence are legitimately reused.
    assert preliminary.overall_verdict is not None
    assert preliminary.overall_explanation
    assert len(preliminary.evidence) == 1
    codes = [warning.code for warning in preliminary.warnings]
    assert "preliminary_result" in codes
    assert "full_result_follows" in codes


def test_a_similar_claim_does_not_inherit_the_cached_moderation_flags() -> None:
    cached = _cached_row()
    preliminary = _from_cached(
        cached,
        job=_job(),
        text="Existing rents barely moved last year.",
        decision_detected="en",
        decision_response="en",
        payload={"moderation": _moderation()},
        similarity=0.91,
    )
    assert preliminary.moderation.flagged is False
    assert preliminary.moderation.categories == []
    assert preliminary.moderation.action.value == "allow"


def test_the_same_claim_keeps_its_cached_statements() -> None:
    preliminary = _from_cached(
        _cached_row(),
        job=_job(),
        text=CLAIM,
        decision_detected="en",
        decision_response="en",
        payload={"moderation": _moderation()},
        similarity=1.0,
    )
    assert [statement.text for statement in preliminary.statements] == [CLAIM]
    assert preliminary.statements[0].span.text == CLAIM


class _CacheHitRow:
    def __init__(self, result_id: str) -> None:
        self.result_id = result_id
        self.similarity = 0.99


class _CacheSession:
    def __init__(self, cached: Result) -> None:
        self._cached = cached

    async def execute(self, statement: object, params: dict[str, object]) -> object:
        cached = self._cached
        return _CacheResult(cached.id)

    async def get(self, model: object, key: object) -> Result:
        return self._cached


class _CacheResult:
    def __init__(self, result_id: str) -> None:
        self._row = _CacheHitRow(result_id)

    def first(self) -> _CacheHitRow:
        return self._row


class _EmbedLLM:
    async def embed(self, text: str, *, user_id: str | None = None) -> list[float]:
        return [1.0] + [0.0] * 1023


@pytest.mark.asyncio
async def test_a_legacy_injection_flagged_cache_entry_is_not_served() -> None:
    """Entries written before the write guard must not leak the flag to another user."""
    from app.services.claim_cache import lookup

    cached = sample_result()
    cached.moderation = ModerationInfo(
        flagged=True, categories=["prompt_injection"], action="flag_only"
    )
    row = result_to_row(cached, user_id="usr_old")
    hit = await lookup(
        _CacheSession(row),  # type: ignore[arg-type]
        _EmbedLLM(),  # type: ignore[arg-type]
        claim="A similar claim.",
        language="en",
        corpus_version="sha256:preview",
        gate_min_quality="B",
        threshold=0.5,
        user_id=None,
    )
    assert hit is None


@pytest.mark.asyncio
async def test_an_allow_cached_result_is_still_served() -> None:
    from app.services.claim_cache import lookup

    cached = sample_result()
    row = result_to_row(cached, user_id="usr_old")
    hit = await lookup(
        _CacheSession(row),  # type: ignore[arg-type]
        _EmbedLLM(),  # type: ignore[arg-type]
        claim="A similar claim.",
        language="en",
        corpus_version="sha256:preview",
        gate_min_quality="B",
        threshold=0.5,
        user_id=None,
    )
    assert hit is not None
    assert hit[0].id == row.id
