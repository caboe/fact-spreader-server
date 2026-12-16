"""Verification keeps both stances for one evidence id (partially_false).

Baseline B showed claim-030 and claim-032 where one passage supported one material part and
refuted another, but verification proposed ``false`` with one refuting link and the old
validator kept only the first stance per evidence id. ``_validate`` now dedupes by
(id, stance), so a partially supported statement can carry both sides.
"""

from __future__ import annotations

import pytest
from app.llm.client import LLMOutputError
from app.pipeline.verification import VerificationOutput, _validate
from app.services.methodology import Methodology

METHODOLOGY = Methodology(checklists={}, patterns={}, patterns_version="test")


def _output(
    evidence: list[dict[str, object]], verdict: str = "partially_false"
) -> VerificationOutput:
    return VerificationOutput.model_validate({"verdict": verdict, "evidence": evidence})


def test_validation_keeps_supports_and_refutes_for_the_same_evidence_id() -> None:
    output = _output(
        [
            {"id": "E1", "stance": "supports", "relevance": 0.9},
            {"id": "E1", "stance": "refutes", "relevance": 0.8},
        ]
    )
    proposal = _validate(output, {"E1"}, confounder_ids=set(), methodology=METHODOLOGY)
    assert proposal.verdict.value == "partially_false"
    assert [(link.id, link.stance) for link in proposal.links] == [
        ("E1", "supports"),
        ("E1", "refutes"),
    ]


def test_validation_keeps_the_first_link_per_id_and_stance() -> None:
    output = _output(
        [
            {"id": "E1", "stance": "supports", "relevance": 0.9},
            {"id": "E1", "stance": "supports", "relevance": 0.2},
            {"id": "E1", "stance": "refutes", "relevance": 0.7},
            {"id": "E2", "stance": "context", "relevance": 0.5},
        ]
    )
    proposal = _validate(output, {"E1", "E2"}, confounder_ids=set(), methodology=METHODOLOGY)
    assert [(link.id, link.stance, link.relevance) for link in proposal.links] == [
        ("E1", "supports", 0.9),
        ("E1", "refutes", 0.7),
        ("E2", "context", 0.5),
    ]


def test_validation_still_rejects_an_unknown_evidence_id() -> None:
    output = _output([{"id": "E9", "stance": "supports", "relevance": 0.9}])
    with pytest.raises(LLMOutputError):
        _validate(output, {"E1"}, confounder_ids=set(), methodology=METHODOLOGY)
