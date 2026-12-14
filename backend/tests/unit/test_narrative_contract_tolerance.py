# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contract tolerance around the narrative statement fields (plan §4.1, §4.8).

Results are stored as JSONB and clients are generated from the OpenAPI document, so
an additive field has to be tolerated in both directions: an old stored payload must
parse with the defaults, and a payload from a newer version must ignore fields an
older reader does not know. These tests pin that tolerance over plain data.
"""

from __future__ import annotations

import pytest
from app.contracts.api import CheckRequest, FactCheckResult, Statement
from app.contracts.enums import StatementLayer
from pydantic import ValidationError


def _old_statement_payload() -> dict[str, object]:
    text = "Germany averages 34.2 hours of work per week."
    return {
        "id": "S1",
        "text": text,
        "span": {"start": 0, "end": len(text), "text": text},
        "kind": "fact",
        "checkworthy": True,
        "verdict": "true",
    }


def _narrative_statement_payload() -> dict[str, object]:
    payload = _old_statement_payload()
    payload.update(
        {
            "layer": "narrative",
            "checkworthy": False,
            "verdict": None,
            "narrative": {
                "pattern": "false_causality",
                "framing_summary": "The conclusion outruns the evidence.",
                "missing_context": [],
                "evidence": [],
            },
        }
    )
    return payload


def _old_result_payload() -> dict[str, object]:
    return {
        "id": "fc_test",
        "job_id": "job_test",
        "status": "complete",
        "input": {"type": "text", "text": "Germany averages 34.2 hours of work per week."},
        "detected_language": "en",
        "response_language": "en",
        "statements": [_old_statement_payload()],
        "pipeline": {"corpus_version": "sha256:test", "config_hash": "sha256:test"},
        "created_at": "2026-12-14T00:00:00Z",
    }


def test_a_statement_stored_before_the_layer_fields_parses_as_a_fact() -> None:
    """Backward compatibility without a migration: an old JSONB statement gains the
    layer=fact default and no narrative analysis."""
    statement = Statement.model_validate(_old_statement_payload())
    assert statement.layer is StatementLayer.FACT
    assert statement.narrative is None


def test_a_result_stored_before_the_flag_parses_with_narrative_analysis_off() -> None:
    """Old JSONB results keep loading with include_narratives=false and fact statements."""
    result = FactCheckResult.model_validate(_old_result_payload())
    assert result.include_narratives is False
    assert result.statements[0].layer is StatementLayer.FACT
    assert result.statements[0].narrative is None


def test_unknown_fields_in_a_newer_statement_payload_are_ignored() -> None:
    """An older reader ignores fields a newer writer adds at the statement and analysis
    level; the generated client relies on the same additive tolerance."""
    payload = _narrative_statement_payload()
    payload["future_layer_field"] = {"score": 0.9}
    narrative = dict(payload["narrative"])  # type: ignore[arg-type]
    narrative["future_framing_field"] = True
    payload["narrative"] = narrative
    statement = Statement.model_validate(payload)
    assert "future_layer_field" not in statement.model_dump()
    assert statement.narrative is not None
    assert "future_framing_field" not in statement.narrative.model_dump()


def test_a_check_request_without_include_narratives_defaults_to_pure_fact_analysis() -> None:
    request = CheckRequest.model_validate(
        {"input": {"type": "text", "text": "Germany averages 34.2 hours of work per week."}}
    )
    assert request.include_narratives is False


def test_a_narrative_statement_carrying_a_verdict_is_rejected() -> None:
    payload = _narrative_statement_payload()
    payload["verdict"] = "true"
    with pytest.raises(ValidationError):
        Statement.model_validate(payload)


def test_a_narrative_statement_marked_checkworthy_is_rejected() -> None:
    payload = _narrative_statement_payload()
    payload["checkworthy"] = True
    with pytest.raises(ValidationError):
        Statement.model_validate(payload)


def test_a_narrative_statement_without_a_framing_summary_is_rejected() -> None:
    payload = _narrative_statement_payload()
    narrative = dict(payload["narrative"])  # type: ignore[arg-type]
    narrative["framing_summary"] = "   "
    payload["narrative"] = narrative
    with pytest.raises(ValidationError):
        Statement.model_validate(payload)
