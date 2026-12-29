"""The check pipeline: extract → retrieve → verify/audit → gate → deterministic substance.

The model never writes the final verdict object. Verification returns structured
proposals; this module validates against the retrieved evidence, applies the pure gate,
detects contradictions, computes the overall verdict and builds the report.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.contracts.api import (
    ArgumentIssue,
    CompactReport,
    Contradiction,
    Evidence,
    EvidenceLink,
    FactCheckResult,
    InputInfo,
    ModerationInfo,
    NarrativeAnalysis,
    PipelineInfo,
    Provenance,
    SourceQualityBasis,
    Statement,
    WarningInfo,
    WhatIsMissing,
    WhatIsTrue,
    WhatIsUnverifiable,
)
from app.contracts.enums import (
    DocumentRole,
    InterpretationPolicy,
    Stance,
    StatementLayer,
    TurnType,
    Verdict,
)
from app.core.config import Settings
from app.core.ids import new_id, normalize_text, sha256_text, utcnow
from app.db.models import (
    ContradictionRecord,
    CorpusGap,
    Document,
    DocumentVersion,
    Instance,
    Passage,
)
from app.llm.aliases import FS_AUDIT, FS_EXTRACT, FS_MODERATION, FS_VERIFY
from app.llm.client import LLMError, StructuredLLM
from app.pipeline.compact import build_compact
from app.pipeline.extraction import (
    EXTRACTION_PROMPT_VERSION,
    ExtractionResult,
    extract_statements,
)
from app.pipeline.gate import GateConfig, gate_statement, overall_verdict
from app.pipeline.translation import translate_evidence
from app.pipeline.verification import (
    VERIFICATION_PROMPT_VERSION,
    VerificationProposal,
    verify_statement,
)
from app.retrieval.lightrag import LightRAGClient, LightRAGError, RetrievalChunk
from app.retrieval.relevance import Embedder, build_retriever
from app.services.chunk_integrity import chunk_matches_version
from app.services.gate_policy import effective_gate_min_quality
from app.services.interpretation_policy import effective_interpretation_policy
from app.services.language import LanguageService
from app.services.methodology import Confounder, Methodology
from app.services.moderation import MODERATION_PROMPT_VERSION
from app.services.publishers import PublisherRegistry
from app.services.source_refs import parse_sources
from app.services.templates import (
    gate_fallback_text,
    no_matching_rationale,
    overall_explanation,
    refusal_text,
    unsupported_language_notice,
)
from app.version import __version__

logger = logging.getLogger(__name__)

PIPELINE_VERSION = "1"
PROMPT_VERSIONS = {
    "extract": EXTRACTION_PROMPT_VERSION,
    "verify": VERIFICATION_PROMPT_VERSION,
    "moderation": MODERATION_PROMPT_VERSION,
}
_CONFOUNDER_TOPICS = {
    "crime_statistics": {"racism", "politics"},
    "labor_statistics": {"economics", "poverty"},
}


class PipelineLLM(StructuredLLM, Embedder, Protocol):
    """The gateway client: structured chat for the stages, embeddings for the relevance cut."""


class PipelineError(RuntimeError):
    def __init__(self, code: str, detail: str, *, retryable: bool = False) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.retryable = retryable


@dataclass
class PipelineOutcome:
    result: FactCheckResult
    compact: CompactReport
    gap_query: str | None = None
    no_matching_document: bool = False


def _visible_statements(statements: list[Statement], include_narratives: bool) -> list[Statement]:
    """Rule (D-H): the default result is pure fact analysis, so narrative statements
    leave it entirely; with ``include_narratives`` they appear in the separate framing
    section, still without a verdict and without influencing the overall verdict."""
    if include_narratives:
        return list(statements)
    return [s for s in statements if s.layer is not StatementLayer.NARRATIVE]


def _ground_narrative(
    narrative: NarrativeAnalysis,
    *,
    methodology: Methodology,
    topics: list[str],
    language: str,
    evidence_ids: set[str],
) -> NarrativeAnalysis:
    """Ground a narrative statement's framing analysis in code (registry rule 5).

    This is the final authority behind the extraction prompt's known ids: an
    unknown ``pattern`` is dropped (set to ``None``) rather than stored, the
    pattern's ``related_confounders`` are resolved against the methodology
    checklists and folded into ``missing_context``, and ``evidence`` is
    intersected with the evidence ids the check actually produced (rule 5:
    narrative evidence must be a subset of the result evidence ids). Pure and
    stateless: no LLM call, no corpus retrieval. The same-check fact statements
    are already in the result; the confounder hints come from the registry, not
    from new retrieval — the Phase 2 retrieval decision (D-I).

    Routed checklists win: confounders are looked up in the narrative's routed
    topics first (``topics``/``domain_tags``), then in every other checklist.
    The hint folded into ``missing_context`` is the German checklist phrase for
    a German response, otherwise the confounder label; an entry that already
    covers the hint (substring either way) is not duplicated.
    """
    pattern = narrative.pattern
    if pattern is not None and pattern not in methodology.patterns:
        pattern = None
    missing_context = list(narrative.missing_context)
    if pattern is not None:
        related = methodology.patterns[pattern].get("related_confounders")
        if isinstance(related, list):
            by_id: dict[str, Confounder] = {}
            routed = [methodology.checklists[t] for t in topics if t in methodology.checklists]
            rest = [
                checklist
                for topic, checklist in methodology.checklists.items()
                if topic not in topics
            ]
            for checklist in [*routed, *rest]:
                for confounder in checklist.confounders:
                    by_id.setdefault(confounder.id, confounder)
            for confounder_id in related:
                related_confounder = by_id.get(str(confounder_id))
                if related_confounder is None:
                    continue
                hint = (
                    related_confounder.retrieval_hint_de
                    if language == "de" and related_confounder.retrieval_hint_de
                    else related_confounder.label
                )
                lowered = hint.lower()
                if not any(
                    lowered in entry.lower() or entry.lower() in lowered
                    for entry in missing_context
                ):
                    missing_context.append(hint)
    evidence = [item for item in narrative.evidence if item in evidence_ids]
    return narrative.model_copy(
        update={"pattern": pattern, "missing_context": missing_context, "evidence": evidence}
    )


@dataclass
class _EvidencePool:
    by_hash: dict[str, Evidence] = field(default_factory=dict)
    by_id: dict[str, Evidence] = field(default_factory=dict)
    next_index: int = 1


async def _ensure_passage(
    session: AsyncSession,
    *,
    document_version_id: str,
    passage_hash: str,
    text: str,
    locator: str | None,
) -> Passage:
    """Return the stored passage for a retrieved chunk, inserting it idempotently.

    Passages are keyed by (document_version_id, content_hash). When two concurrent checks
    retrieved the same chunk, both inserted that key in their long-lived job transactions
    and the loser failed with a unique violation on uq_passage_version_hash, turning the
    job into an internal error (observed in baseline-B run 1). The insert now runs in its
    own short transaction with ON CONFLICT DO NOTHING, so both callers read the same row
    without holding the key for the rest of the check.
    """
    existing = (
        await session.execute(
            select(Passage).where(
                Passage.document_version_id == document_version_id,
                Passage.content_hash == passage_hash,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    engine = session.bind
    if not isinstance(engine, AsyncEngine):
        raise TypeError("the pipeline session must be bound to an engine")
    async with AsyncSession(bind=engine, expire_on_commit=False) as side_session:
        await side_session.execute(
            pg_insert(Passage)
            .values(
                id=new_id("psg"),
                document_version_id=document_version_id,
                content_hash=passage_hash,
                text=text,
                locator=locator,
                created_at=utcnow(),
            )
            .on_conflict_do_nothing(constraint="uq_passage_version_hash")
        )
        await side_session.commit()
        return (
            await side_session.execute(
                select(Passage).where(
                    Passage.document_version_id == document_version_id,
                    Passage.content_hash == passage_hash,
                )
            )
        ).scalar_one()


class CheckPipeline:
    def __init__(
        self,
        *,
        settings: Settings,
        llm: PipelineLLM,
        lightrag: LightRAGClient,
        publishers: PublisherRegistry,
        methodology: Methodology,
        language: LanguageService,
        session: AsyncSession,
        instance: Instance,
    ) -> None:
        self.settings = settings
        self.llm = llm
        self.lightrag = lightrag
        self.publishers = publishers
        self.methodology = methodology
        self.language = language
        self.session = session
        self.instance = instance
        # One value per job: every statement of one result is gated with the value the
        # instance had when the worker claimed the job (PROTOCOL §2.5, D145).
        self.gate_min_quality = effective_gate_min_quality(instance)
        self.interpretation_policy = effective_interpretation_policy(instance)
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise TypeError("the pipeline session must be bound to an engine")
        # One retrieval path for checks, research and /retrieval (DECISIONS.md D68).
        self.retriever = build_retriever(settings, lightrag=lightrag, embedder=llm, engine=engine)

    async def run(
        self,
        *,
        result_id: str,
        job_id: str,
        user_id: str | None,
        text: str,
        response_language: str | None,
        turn_type: TurnType,
        moderation: ModerationInfo,
        source_url: str | None = None,
        source_file_name: str | None = None,
        source_media_type: str | None = None,
        source_size_bytes: int | None = None,
        source_image: bool = False,
        context: list[dict[str, str]] | None = None,
        include_narratives: bool = False,
        on_statement: Callable[[Statement], Awaitable[None]] | None = None,
    ) -> PipelineOutcome:
        started = utcnow()
        normalized = normalize_text(text)
        decision = self.language.resolve(normalized, response_language)
        warnings: list[WarningInfo] = []
        if decision.unsupported:
            warnings.append(
                WarningInfo(
                    code="unsupported_language",
                    message=unsupported_language_notice(decision.response),
                )
            )

        extraction = await extract_statements(
            self.llm,
            text=normalized,
            language=decision.detected,
            topics=list(self.methodology.checklists),
            domain_tags=sorted(
                {
                    tag
                    for checklist in self.methodology.checklists.values()
                    for tag in checklist.domain_tags
                }
            ),
            user_id=user_id,
            patterns=sorted(self.methodology.patterns),
        )
        if extraction.skipped:
            warnings.append(
                WarningInfo(
                    code="parse_warning",
                    message="The extractor returned statements whose spans could not be located.",
                )
            )
        if extraction.statements and not any(s.checkworthy for s in extraction.statements):
            warnings.append(
                WarningInfo(
                    code="audit_incomplete",
                    message="Only non-checkable statements were extracted.",
                )
            )

        statements: list[Statement] = []
        pool = _EvidencePool()
        argument_issues: list[ArgumentIssue] = []
        contradictions: list[Contradiction] = []
        contradiction_rows: list[ContradictionRecord] = []
        any_checkworthy = False
        any_matching = False

        for index, located in enumerate(extraction.statements, start=1):
            statement_id = f"S{index}"
            if not located.checkworthy:
                # Narrative-layer statements take the same path: stored bare, no
                # retrieval, no verification, no verdict. They never enter the
                # overall verdict or the gate. Their framing analysis is grounded
                # here in code (registry rule 5): unknown pattern ids are dropped
                # and the pattern's related confounders are folded into
                # missing_context from the methodology checklists.
                narrative = located.narrative
                if located.layer is StatementLayer.NARRATIVE and narrative is not None:
                    narrative = _ground_narrative(
                        narrative,
                        methodology=self.methodology,
                        topics=located.topics or self._infer_topics(located.domain_tags),
                        language=decision.response,
                        evidence_ids=set(pool.by_id),
                    )
                statements.append(
                    Statement(
                        id=statement_id,
                        text=located.text,
                        span=located.span,
                        kind=located.kind,
                        checkworthy=False,
                        relevance=located.relevance,
                        language=decision.detected,
                        scope=located.scope,
                        topics=located.topics,
                        domain_tags=located.domain_tags,
                        layer=located.layer,
                        narrative=narrative,
                    )
                )
                if on_statement is not None and (
                    include_narratives or statements[-1].layer is not StatementLayer.NARRATIVE
                ):
                    await on_statement(statements[-1])
                continue
            any_checkworthy = True
            topics = located.topics or self._infer_topics(located.domain_tags)
            confounders = self.methodology.confounders_for(topics)
            staleness_days = self.methodology.staleness_days_for(topics)
            try:
                retrieval = await self.retriever.retrieve(
                    _retrieval_query(located.text, extraction, located.keywords_low),
                    relevance_text=located.text,
                    user_id=user_id,
                    high_level_keywords=_dedupe(
                        [*extraction.keywords_high, *located.keywords_high]
                    )[:8],
                    low_level_keywords=_dedupe([*extraction.keywords_low, *located.keywords_low])[
                        :16
                    ],
                )
            except (LightRAGError, LLMError) as exc:
                raise PipelineError(
                    "retrieval_unavailable",
                    f"The retrieval service failed: {exc}",
                    retryable=True,
                ) from exc
            candidates = await self._candidates(
                retrieval.chunks,
                pool=pool,
                statement_text=located.text,
            )
            if candidates:
                any_matching = True
                proposal = await verify_statement(
                    self.llm,
                    statement_text=located.text,
                    statement_scope=located.scope,
                    language=decision.response,
                    topics=topics,
                    candidates=candidates,
                    confounders=confounders,
                    methodology=self.methodology,
                    staleness_days=staleness_days,
                    user_id=user_id,
                    interpretation_policy=self.interpretation_policy,
                )
                if confounders and not proposal.audit_complete:
                    extra = await self._targeted_candidates(located.text, confounders, pool=pool)
                    known = {item.id for item in candidates}
                    new_candidates = [item for item in extra if item.id not in known]
                    if new_candidates:
                        candidates = [*candidates, *new_candidates]
                        proposal = await verify_statement(
                            self.llm,
                            statement_text=located.text,
                            statement_scope=located.scope,
                            language=decision.response,
                            topics=topics,
                            candidates=candidates,
                            confounders=confounders,
                            methodology=self.methodology,
                            staleness_days=staleness_days,
                            user_id=user_id,
                            interpretation_policy=self.interpretation_policy,
                        )
            else:
                proposal = VerificationProposal(
                    verdict=Verdict.INSUFFICIENT_EVIDENCE,
                    rationale=no_matching_rationale(decision.response),
                    links=[],
                    what_is_true=[],
                    what_is_missing=[],
                    what_is_unverifiable=[],
                    argument_issues=[],
                    audit_complete=False,
                    warnings=["no_matching_document"],
                )
                warnings.append(
                    WarningInfo(
                        code="no_matching_document",
                        message=no_matching_rationale(decision.response),
                        statement_id=statement_id,
                    )
                )
            time_start = located.scope.time_scope.start if located.scope.time_scope else None
            time_end = located.scope.time_scope.end if located.scope.time_scope else None
            decision_gate = gate_statement(
                proposal,
                evidence_by_id={item.id: item for item in pool.by_id.values()},
                time_scope_start=time_start,
                time_scope_end=time_end,
                temporal_mode=located.scope.temporal_mode,
                config=GateConfig(
                    required=1,
                    min_quality=self.gate_min_quality,
                    staleness_days=staleness_days,
                    interpretation_policy=self.interpretation_policy,
                ),
            )
            statement_warnings = list(decision_gate.warnings)
            context_warning = interpretation_context_warning(
                proposal, pool.by_id, self.interpretation_policy
            )
            if context_warning is not None:
                statement_warnings.append(context_warning)
                decision_gate.warnings.append(context_warning)
            for code in proposal.warnings:
                if code == "no_matching_document":
                    continue
                statement_warnings.append(WarningInfo(code=code, message=code.replace("_", " ")))
            statement_warnings = _dedupe_warnings(statement_warnings)
            statement = self._build_statement(
                statement_id=statement_id,
                located=located,
                language=decision.detected,
                response_language=decision.response,
                proposal=proposal,
                gate=decision_gate,
                warnings=statement_warnings,
                evidence_by_id={item.id: item for item in pool.by_id.values()},
            )
            statements.append(statement)
            if on_statement is not None:
                await on_statement(statement)
            warnings.extend(
                warning.model_copy(update={"statement_id": statement_id})
                for warning in decision_gate.warnings
            )
            for issue in proposal.argument_issues:
                argument_issues.append(
                    ArgumentIssue(
                        pattern=issue.pattern,
                        statement_ids=[statement_id],
                        explanation=issue.explanation,
                        evidence=issue.evidence,
                    )
                )
            if decision_gate.contradiction is not None:
                contradiction_id = new_id("ctr")
                contradictions.append(
                    Contradiction(
                        id=contradiction_id,
                        statement_id=statement_id,
                        supporting_evidence=decision_gate.contradiction.supporting_evidence,
                        refuting_evidence=decision_gate.contradiction.refuting_evidence,
                        scope_comparison=decision_gate.contradiction.scope_comparison,
                        detected_at=utcnow(),
                    )
                )
                contradiction_rows.append(
                    ContradictionRecord(
                        id=contradiction_id,
                        statement_text=located.text,
                        result_ids=[result_id],
                        supporting=_evidence_refs(
                            decision_gate.contradiction.supporting_evidence, pool.by_id
                        ),
                        refuting=_evidence_refs(
                            decision_gate.contradiction.refuting_evidence, pool.by_id
                        ),
                        state="open",
                        detected_at=utcnow(),
                    )
                )

        overall = overall_verdict([statement.verdict for statement in statements])
        if not any_checkworthy:
            overall = Verdict.NOT_CHECKABLE
        explanation = overall_explanation(overall, decision.response)
        if not any_checkworthy:
            explanation = overall_explanation(Verdict.NOT_CHECKABLE, decision.response)
        if not any_matching and any_checkworthy:
            warnings.append(
                WarningInfo(
                    code="no_matching_document",
                    message=no_matching_rationale(decision.response),
                )
            )
        if source_image:
            warnings.append(
                WarningInfo(
                    code="image_authenticity_not_checked",
                    message=(
                        "Only statements in the image were checked; the image's authenticity "
                        "was not checked."
                    ),
                )
            )
        warnings = _dedupe_warnings(warnings)
        cited_ids = _cited_evidence_ids(statements)
        evidence = [pool.by_id[eid] for eid in cited_ids if eid in pool.by_id]
        if any(item.passage_language != decision.response for item in evidence):
            try:
                await translate_evidence(
                    self.llm,
                    evidence,
                    target_language=decision.response,
                    user_id=user_id,
                )
            except LLMError:
                warnings.append(
                    WarningInfo(
                        code="translation_unavailable",
                        message="Evidence translation could not be produced; the originals remain.",
                    )
                )
        result = FactCheckResult(
            id=result_id,
            job_id=job_id,
            version=1,
            status="complete",
            preliminary=False,
            turn_type=turn_type,
            input=InputInfo(
                type="image"
                if source_image
                else ("url" if source_url else ("file" if source_file_name else "text")),
                text=normalized,
                language=decision.detected,
                url=source_url,
                file_name=source_file_name,
                media_type=source_media_type,
                size_bytes=source_size_bytes,
                context={"messages": context} if context else None,
                sha256=sha256_text(normalized),
            ),
            detected_language=decision.detected,
            response_language=decision.response,
            overall_verdict=overall,
            overall_explanation=explanation,
            # Default (include_narratives=False) is pure fact analysis: narrative
            # statements leave the result entirely. True includes them in the
            # separate framing section; they still carry no verdict and never
            # influence the overall verdict or the gate.
            include_narratives=include_narratives,
            statements=_visible_statements(statements, include_narratives),
            evidence=evidence,
            contradictions=contradictions,
            argument_issues=_dedupe_issues(argument_issues),
            clarification_questions=[],
            moderation=moderation,
            warnings=warnings,
            pipeline=self._pipeline_info(),
            created_at=started,
            completed_at=utcnow(),
        )
        gap_query: str | None = None
        if any_checkworthy and not any_matching:
            gap_query = normalized
            await self._upsert_gap(
                query=normalized,
                language=decision.detected,
                topics=extraction.topics,
                result_id=result_id,
            )
        for row in contradiction_rows:
            self.session.add(row)
        compact = build_compact(result)
        return PipelineOutcome(
            result=result,
            compact=compact,
            gap_query=gap_query,
            no_matching_document=not any_matching and any_checkworthy,
        )

    def _build_statement(
        self,
        *,
        statement_id: str,
        located: Any,
        language: str,
        response_language: str,
        proposal: VerificationProposal,
        gate: Any,
        warnings: list[WarningInfo],
        evidence_by_id: dict[str, Evidence],
    ) -> Statement:
        links = [
            EvidenceLink(
                evidence_id=link.id,
                stance=Stance(link.stance),
                relevance=link.relevance,
                addresses_confounders=link.addresses_confounders,
            )
            for link in proposal.links
        ]
        true_items = [
            WhatIsTrue(text=item.text, evidence=item.evidence) for item in proposal.what_is_true
        ]
        missing_items = [
            WhatIsMissing(text=item.text, confounder=item.confounder, evidence=item.evidence)
            for item in proposal.what_is_missing
        ]
        unverifiable = [
            WhatIsUnverifiable(text=item.text, reason=item.reason)
            for item in proposal.what_is_unverifiable
        ]
        if gate.gate.downgraded:
            true_items = []
            for item in missing_items:
                unverifiable.append(
                    WhatIsUnverifiable(
                        text=item.text,
                        reason="audit_incomplete"
                        if gate.gate.reason == "audit_incomplete"
                        else "other",
                    )
                )
            missing_items = []
            unverifiable.append(
                WhatIsUnverifiable(
                    text=gate_fallback_text(response_language),
                    reason="other",
                )
            )
        figure_dependent = any(
            (figure := evidence_by_id[link.evidence_id].provenance.figure) is not None
            and not figure.editor_checked
            for link in links
            if link.evidence_id in evidence_by_id
        )
        return Statement(
            id=statement_id,
            text=located.text,
            span=located.span,
            kind=located.kind,
            checkworthy=located.checkworthy,
            relevance=located.relevance,
            language=language,
            scope=located.scope,
            topics=located.topics,
            domain_tags=located.domain_tags,
            layer=located.layer,
            narrative=located.narrative,
            verdict=gate.verdict,
            verdict_rationale=proposal.rationale,
            evidence_links=links,
            what_is_true=true_items,
            what_is_missing=missing_items,
            what_is_unverifiable=unverifiable,
            gate=gate.gate,
            relies_on_figure_description=figure_dependent,
            warnings=warnings,
        )

    def _infer_topics(self, domain_tags: list[str]) -> list[str]:
        inferred: list[str] = []
        for topic, tags in _CONFOUNDER_TOPICS.items():
            if set(tags) & set(domain_tags):
                inferred.append(topic)
        return inferred

    async def _targeted_candidates(
        self,
        statement: str,
        confounders: list[Confounder],
        *,
        pool: _EvidencePool,
    ) -> list[Evidence]:
        """One targeted retrieval round for an open confounder (IMPLEMENT Phase 3).

        The statement and checklist hints are the query. A retrieval failure leaves the
        audit open instead of failing the whole check; the gate already refuses to return
        ``true`` with an incomplete audit.
        """
        hints: list[str] = []
        for confounder in confounders:
            hints.extend(
                value
                for value in (
                    confounder.label,
                    confounder.retrieval_hint,
                    confounder.retrieval_hint_de,
                )
                if value
            )
        query = f"{statement} {' '.join(hints)}"[:1000]
        try:
            # The confounder hints are what this round looks for, so they are part of the
            # text the passages are scored against.
            retrieval = await self.retriever.retrieve(query, top_k=16, chunk_top_k=10)
        except (LightRAGError, LLMError):
            logger.warning("targeted_retrieval_unavailable")
            return []
        return await self._candidates(retrieval.chunks, pool=pool, statement_text=statement)

    async def _resolve_chunk_version(
        self, chunk: RetrievalChunk
    ) -> tuple[DocumentVersion, Document] | None:
        """Resolve a retrieved chunk to the approved version whose text contains it.

        ``file_path`` is ``<document_id>@v<version>`` (LightRAG joins shared chunks with
        ``<SEP>``). The reference must match exactly and the chunk text must be a verbatim
        part of the approved ``content_md``. Without the text check, a chunk inserted into
        an open LightRAG instance would appear as evidence with an approved document's
        title, publisher and grade (finding H2).
        """
        sources = parse_sources(chunk.file_path)
        if not sources:
            return None
        if not chunk.content.strip():
            return None
        for document_id, version_number in sources:
            row = (
                await self.session.execute(
                    select(DocumentVersion, Document)
                    .join(Document, Document.id == DocumentVersion.document_id)
                    .where(
                        DocumentVersion.document_id == document_id,
                        DocumentVersion.version == version_number,
                    )
                )
            ).first()
            if row is None:
                continue
            version_row, document = row
            # The metadata shown with the passage belongs to the current approved version
            # and the chunk text must be part of it (shared with research/raw retrieval).
            if chunk_matches_version(chunk.content, document, version_row):
                return version_row, document
        logger.warning(
            "lightrag_chunk_unverified",
            extra={"event": "retrieval", "file_path": (chunk.file_path or "")[:200]},
        )
        return None

    async def _candidates(
        self,
        chunks: list[RetrievalChunk],
        *,
        pool: _EvidencePool,
        statement_text: str,
    ) -> list[Evidence]:
        candidates: list[Evidence] = []
        seen_keys: set[str] = set()
        for chunk in chunks:
            resolved = await self._resolve_chunk_version(chunk)
            if resolved is None:
                continue
            version_row, document = resolved
            passage_hash = sha256_text(chunk.content)
            existing = pool.by_hash.get(passage_hash)
            if existing is not None:
                if existing.id not in seen_keys:
                    candidates.append(existing)
                    seen_keys.add(existing.id)
                continue
            passage = await _ensure_passage(
                self.session,
                document_version_id=version_row.id,
                passage_hash=passage_hash,
                text=chunk.content,
                locator=f"chunk {chunk.order}" if chunk.order is not None else None,
            )
            evidence_id = f"E{pool.next_index}"
            pool.next_index += 1
            basis_stored = dict(document.source_quality_basis or {})
            if basis_stored.get("source") == "document_override":
                # An explicit document-level grade (for example the synthetic evaluation
                # corpus) wins over the shipped publisher list at retrieval time too.
                grade = document.source_quality
                basis_data = basis_stored
            else:
                resolution = self.publishers.resolve(
                    publisher=document.publisher, url=document.url, doi=document.doi
                )
                grade = resolution.grade
                basis_data = resolution.basis.model_dump(mode="json")
            evidence = Evidence(
                id=evidence_id,
                evidence_id=passage.id,
                passage=chunk.content,
                passage_language=document.language,
                passage_translation=None,
                passage_hash=passage_hash,
                evidence_tier=1,
                relevance=max(0.0, min(1.0, chunk.score if chunk.score is not None else 0.5)),
                independence_key=_independence_key(document),
                provenance=Provenance(
                    document_id=document.id,
                    document_version=version_row.version,
                    title=document.title,
                    publisher=document.publisher,
                    authors=list(document.authors or []),
                    publication_date=document.publication_date,
                    url=document.url,
                    doi=document.doi,
                    locator=passage.locator,
                    dataset_id=document.dataset_id,
                    source_quality=grade,
                    source_quality_basis=SourceQualityBasis(**basis_data),
                    domain_tags=list(document.domain_tags or []),
                    language=document.language,
                    license=document.license,
                    redistribution=document.redistribution,
                    curator_organization=self.instance.organization,
                    origin_instance_id=document.origin_instance_id,
                    origin_document_id=document.origin_document_id,
                    via_instance_id=document.via_instance_id,
                    approved_at=document.approved_at,
                    indexed_at=document.updated_at,
                    document_role=DocumentRole(
                        getattr(document, "document_role", None) or "evidence"
                    ),
                ),
            )
            pool.by_hash[passage_hash] = evidence
            pool.by_id[evidence_id] = evidence
            candidates.append(evidence)
            seen_keys.add(evidence_id)
        return candidates

    async def _upsert_gap(
        self, *, query: str, language: str, topics: list[str], result_id: str
    ) -> None:
        normalized = _normalize_topic(query)
        existing = (
            await self.session.execute(
                select(CorpusGap).where(CorpusGap.normalized_topic == normalized)
            )
        ).scalar_one_or_none()
        now = utcnow()
        if existing is None:
            self.session.add(
                CorpusGap(
                    id=new_id("gap"),
                    normalized_topic=normalized,
                    query=query[:2000],
                    language=language,
                    topics=topics,
                    frequency=1,
                    sample_result_ids=[result_id],
                    state="open",
                    first_seen=now,
                    last_seen=now,
                )
            )
        else:
            existing.frequency += 1
            existing.last_seen = now
            samples = list(existing.sample_result_ids or [])
            if result_id not in samples:
                samples.append(result_id)
            existing.sample_result_ids = samples[-20:]

    def _pipeline_info(self) -> PipelineInfo:
        return PipelineInfo(
            software_version=__version__,
            pipeline_version=PIPELINE_VERSION,
            corpus_version=self.instance.corpus_version,
            config_hash=config_hash(
                self.settings,
                self.publishers,
                self.methodology,
                self.gate_min_quality,
                self.interpretation_policy.value,
            ),
            publisher_list_version=self.publishers.version,
            embedding_model_id=None,
            interpretation_policy=self.interpretation_policy,
            models={
                "extract": FS_EXTRACT,
                "verify": FS_VERIFY,
                "audit": FS_AUDIT,
                "moderation": FS_MODERATION,
            },
            prompt_versions=dict(PROMPT_VERSIONS),
        )


def _retrieval_query(
    statement: str, extraction: ExtractionResult, local_keywords: list[str]
) -> str:
    keywords = _dedupe([*extraction.keywords_low, *local_keywords])
    if keywords:
        return f"{statement} {' '.join(keywords[:8])}"
    return statement


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        cleaned = value.strip()
        if cleaned and cleaned.casefold() not in {item.casefold() for item in result}:
            result.append(cleaned)
    return result


def _independence_key(document: Document) -> str:
    if document.doi:
        return f"doi:{_normalize_doi(document.doi)}"
    if document.url:
        parsed = urlparse(document.url)
        host = (parsed.hostname or "").lower()
        path = parsed.path.rstrip("/")
        return f"url:{host}{path}"
    published = document.publication_date.isoformat() if document.publication_date else "undated"
    return f"pub:{document.publisher.casefold()}|{document.title.casefold()}|{published}"


def _normalize_doi(value: str) -> str:
    lowered = value.casefold().strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if lowered.startswith(prefix):
            return lowered[len(prefix) :]
    return lowered


def _normalize_topic(value: str) -> str:
    lowered = re.sub(r"\s+", " ", value.casefold()).strip()
    lowered = re.sub(r"[^\w\s]", "", lowered)
    return lowered[:300] or "empty"


def _evidence_refs(ids: list[str], pool: dict[str, Evidence]) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    for evidence_id in ids:
        item = pool.get(evidence_id)
        if item is None:
            continue
        refs.append(
            {
                "evidence_id": item.evidence_id,
                "document_id": item.provenance.document_id,
                "locator": item.provenance.locator,
            }
        )
    return refs


def _cited_evidence_ids(statements: list[Statement]) -> list[str]:
    seen: list[str] = []
    for statement in statements:
        for link in statement.evidence_links:
            if link.evidence_id not in seen:
                seen.append(link.evidence_id)
        for evidence_items in (statement.what_is_true, statement.what_is_missing):
            for evidence_item in evidence_items:
                for evidence_id in evidence_item.evidence:
                    if evidence_id not in seen:
                        seen.append(evidence_id)
    return seen


def interpretation_context_warning(
    proposal: VerificationProposal,
    evidence_by_id: dict[str, Evidence],
    policy: InterpretationPolicy,
) -> WarningInfo | None:
    """Warn when an interpretation link was proposed under the context-only policy.

    The gate itself never emits this warning (``gate.reason`` carries the downgrade
    reason); the runner attaches it to the statement and result warning lists.
    """
    if policy is not InterpretationPolicy.CONTEXT_ONLY:
        return None
    if not any(
        link.id in evidence_by_id
        and evidence_by_id[link.id].provenance.document_role is DocumentRole.INTERPRETATION
        for link in proposal.links
    ):
        return None
    return WarningInfo(
        code="interpretation_context_only",
        message=(
            "Interpretation sources were retrieved as context only and did not "
            "count toward the gate."
        ),
    )


def _dedupe_warnings(warnings: list[WarningInfo]) -> list[WarningInfo]:
    seen: set[tuple[str, str, str | None]] = set()
    result: list[WarningInfo] = []
    for warning in warnings:
        key = (warning.code, warning.message, warning.statement_id)
        if key not in seen:
            seen.add(key)
            result.append(warning)
    return result


def _dedupe_issues(issues: list[ArgumentIssue]) -> list[ArgumentIssue]:
    seen: set[tuple[str, str]] = set()
    result: list[ArgumentIssue] = []
    for issue in issues:
        key = (issue.pattern, issue.explanation)
        if key not in seen:
            seen.add(key)
            result.append(issue)
        else:
            existing = next(item for item in result if (item.pattern, item.explanation) == key)
            for statement_id in issue.statement_ids:
                if statement_id not in existing.statement_ids:
                    existing.statement_ids.append(statement_id)
    return result


def config_hash(
    settings: Settings,
    publishers: PublisherRegistry,
    methodology: Methodology,
    gate_min_quality: str,
    interpretation_policy: str = "context_only",
) -> str:
    payload = {
        "pipeline": PIPELINE_VERSION,
        "aliases": [FS_EXTRACT, FS_VERIFY, FS_AUDIT, FS_MODERATION],
        "publishers": publishers.version,
        "patterns": methodology.patterns_version,
        "topics": sorted(methodology.checklists),
        "languages": sorted(settings.supported_languages),
        "retrieval_relevance": [
            settings.retrieval_relevance_floor,
            settings.retrieval_relevance_margin,
        ],
        "gate_min_quality": gate_min_quality,
        "interpretation_policy": interpretation_policy,
    }
    return "sha256:" + hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


# A typed helper used by the refusal path so the API and the worker share one shape.
def refused_result(
    *,
    result_id: str,
    job_id: str,
    text: str,
    language: str,
    moderation: ModerationInfo,
    pipeline: PipelineInfo,
    user_id: str | None = None,
) -> FactCheckResult:
    now = utcnow()
    return FactCheckResult(
        id=result_id,
        job_id=job_id,
        version=1,
        status="refused",
        preliminary=False,
        turn_type=TurnType.NEW_CLAIM,
        input=InputInfo(type="text", text=normalize_text(text), language=language),
        detected_language=language,
        response_language=language,
        overall_verdict=None,
        overall_explanation=refusal_text(language),
        statements=[],
        evidence=[],
        moderation=moderation,
        warnings=[WarningInfo(code="moderation_flagged", message="The input was blocked.")],
        pipeline=pipeline,
        created_at=now,
        completed_at=now,
    )
