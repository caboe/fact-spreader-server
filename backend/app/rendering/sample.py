# SPDX-License-Identifier: AGPL-3.0-or-later
"""A fixed, synthetic report for the persona preview in the admin console.

The preview must not spend retrieval or verification calls, and it must not depend on a
real archive entry. This sample is deliberately neutral and small; it exercises a
``true_but_misleading`` verdict with one evidence item and one missing confounder.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.contracts.api import (
    ArgumentIssue,
    Evidence,
    EvidenceLink,
    FactCheckResult,
    InputInfo,
    ModerationInfo,
    PipelineInfo,
    Provenance,
    Scope,
    SourceQualityBasis,
    Span,
    Statement,
    WhatIsMissing,
    WhatIsTrue,
)
from app.contracts.enums import StatementKind, Verdict

CLAIM = "Rents rose by 8 percent in 2025."


def sample_result() -> FactCheckResult:
    evidence = Evidence(
        id="E1",
        evidence_id="psg_preview",
        passage="The new-lease index rose 8 percent; existing rents rose 2 percent.",
        passage_language="en",
        passage_hash="sha256:preview",
        evidence_tier=1,
        relevance=0.9,
        independence_key="doi:preview",
        provenance=Provenance(
            document_id="doc_preview",
            document_version=1,
            title="Housing sample",
            publisher="Federal Statistical Office of Germany (Destatis)",
            source_quality="A",
            source_quality_basis=SourceQualityBasis(source="shipped_list", entry="destatis"),
            language="en",
            origin_instance_id="inst_preview",
            origin_document_id="doc_preview",
        ),
    )
    statement = Statement(
        id="S1",
        text=CLAIM,
        span=Span(start=0, end=len(CLAIM), text=CLAIM),
        kind=StatementKind.FACT,
        checkworthy=True,
        scope=Scope(),
        verdict=Verdict.TRUE_BUT_MISLEADING,
        evidence_links=[EvidenceLink(evidence_id="E1", stance="supports")],
        what_is_true=[WhatIsTrue(text="New-lease rents rose 8 percent.", evidence=["E1"])],
        what_is_missing=[
            WhatIsMissing(
                text="The headline is not the rent existing tenants pay.",
                confounder="base_effect",
                evidence=["E1"],
            )
        ],
    )
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    return FactCheckResult(
        id="fc_preview",
        job_id="job_preview",
        status="complete",
        input=InputInfo(type="text", text=CLAIM, language="en"),
        detected_language="en",
        response_language="en",
        overall_verdict=Verdict.TRUE_BUT_MISLEADING,
        overall_explanation="The 8 percent figure is real for new leases, not for all rents.",
        statements=[statement],
        evidence=[evidence],
        argument_issues=[
            ArgumentIssue(
                pattern="omitted_confounders",
                statement_ids=["S1"],
                explanation="The index covers new leases, so it omits existing tenancies.",
                evidence=["E1"],
            )
        ],
        moderation=ModerationInfo(),
        pipeline=PipelineInfo(corpus_version="sha256:preview", config_hash="sha256:preview"),
        created_at=now,
        completed_at=now,
    )
