"""Wire models for the Phase 1 public surface (PROTOCOL §3 to §4).

These classes are the contract. The API, the database serialization and the generated
OpenAPI all go through them; an ad-hoc dict in a route is a bug.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from app.contracts.enums import (
    DocumentRole,
    InterpretationPolicy,
    JobState,
    ModerationAction,
    OutputFormat,
    ResultStatus,
    Stance,
    StatementKind,
    StatementLayer,
    TemporalMode,
    TurnType,
    Verdict,
)
from app.core.urls import safe_http_url
from app.version import __version__

SourceGrade = Literal["A", "B", "C", "D"]
ReviewQueueSort = Literal[
    "created_at", "publication_date", "source_quality", "title", "publisher", "language"
]
SortDirection = Literal["asc", "desc"]
RawRetrievalMode = Literal["mix", "local", "global", "hybrid", "naive"]


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def _output_http_url(value: Any) -> str | None:
    """Filter a URL on its way out: a non-http(s) value is dropped, never rendered.

    The request contract rejects a bad URL with a 422; an output model must not raise for a
    legacy row. A stored ``javascript:``/``file:``/``data:`` value therefore becomes
    ``None`` so the SPA and the extension never receive it as an ``href`` (finding M13).
    """
    if value is None or isinstance(value, str):
        try:
            return safe_http_url(value)
        except ValueError:
            return None
    return None


# An output-only URL: an absolute http(s) URL or nothing at all.
HttpUrl = Annotated[str | None, BeforeValidator(_output_http_url)]


class TimeScope(ApiModel):
    start: date | None = Field(default=None, alias="from")
    end: date | None = Field(default=None, alias="to")
    raw: str | None = None


class Scope(ApiModel):
    subject: str | None = None
    predicate: str | None = None
    geography: str | None = None
    time_scope: TimeScope | None = None
    temporal_mode: TemporalMode = TemporalMode.CURRENT
    population: str | None = None
    quoted_source: str | None = None


class Span(ApiModel):
    start: int
    end: int
    text: str
    source: Literal["input", "context", "extracted", "ocr", "figure_description"] = "input"


class SourceQualityBasis(ApiModel):
    source: Literal[
        "document_override",
        "local_list",
        "shipped_list",
        "default_unknown",
        "peer_declared",
    ]
    list_version: str | None = None
    entry: str | None = None
    declared_grade: str | None = None
    trust_cap: str | None = None


class FigureInfo(ApiModel):
    figure_id: str
    page: int | None = None
    number: str | None = None
    image_url: str | None = None
    description_model_id: str | None = None
    editor_checked: bool = False


class Provenance(ApiModel):
    document_id: str
    document_version: int
    document_role: DocumentRole = DocumentRole.EVIDENCE
    title: str
    publisher: str
    authors: list[str] = Field(default_factory=list)
    publication_date: date | None = None
    url: HttpUrl = None
    doi: str | None = None
    locator: str | None = None
    dataset_id: str | None = None
    source_quality: str
    source_quality_basis: SourceQualityBasis
    domain_tags: list[str] = Field(default_factory=list)
    language: str
    license: str | None = None
    redistribution: str = "metadata_only"
    curator_organization: str | None = None
    origin_instance_id: str
    origin_document_id: str
    via_instance_id: str | None = None
    approved_at: datetime | None = None
    indexed_at: datetime | None = None
    validation: dict[str, Any] | None = None
    figure: FigureInfo | None = None
    withdrawn: bool = False


class PassageTranslation(ApiModel):
    language: str
    text: str
    machine: bool = True
    model_id: str | None = None
    created_at: datetime | None = None


class Evidence(ApiModel):
    id: str
    evidence_id: str
    passage: str
    passage_language: str
    passage_translation: PassageTranslation | None = None
    passage_hash: str
    evidence_tier: int = 1
    relevance: float = 0.0
    independence_key: str
    provenance: Provenance
    warnings: list[str] = Field(default_factory=list)


class EvidenceLink(ApiModel):
    evidence_id: str
    stance: Stance
    relevance: float = 0.0
    addresses_confounders: list[str] = Field(default_factory=list)


class WhatIsTrue(ApiModel):
    text: str
    evidence: list[str] = Field(default_factory=list)


class WhatIsMissing(ApiModel):
    text: str
    confounder: str | None = None
    evidence: list[str] = Field(default_factory=list)


class WhatIsUnverifiable(ApiModel):
    text: str
    reason: str


class GateInfo(ApiModel):
    required: int = 1
    independent_sources: int = 0
    min_quality: str = "B"
    interpretation_policy: InterpretationPolicy = InterpretationPolicy.CONTEXT_ONLY
    downgraded: bool = False
    reason: str | None = None


class WarningInfo(ApiModel):
    code: str
    message: str
    statement_id: str | None = None


class NarrativeAnalysis(ApiModel):
    """Framing analysis for a layer=narrative statement (docs/PLAN_NARRATIVE_STATEMENTS.md).

    Never carries a verdict. ``pattern`` is an id from methodology/patterns.json when one
    applies; ``framing_summary`` is always present for narrative statements (O4).
    """

    pattern: str | None = None
    framing_summary: str = ""
    missing_context: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)


class Statement(ApiModel):
    id: str
    text: str
    span: Span
    kind: StatementKind
    layer: StatementLayer = StatementLayer.FACT
    narrative: NarrativeAnalysis | None = None
    checkworthy: bool = True
    relevance: float = 0.0
    language: str = "en"
    scope: Scope = Field(default_factory=Scope)
    topics: list[str] = Field(default_factory=list)
    domain_tags: list[str] = Field(default_factory=list)
    verdict: Verdict | None = None
    verdict_rationale: str | None = None
    evidence_links: list[EvidenceLink] = Field(default_factory=list)
    what_is_true: list[WhatIsTrue] = Field(default_factory=list)
    what_is_missing: list[WhatIsMissing] = Field(default_factory=list)
    what_is_unverifiable: list[WhatIsUnverifiable] = Field(default_factory=list)
    gate: GateInfo = Field(default_factory=GateInfo)
    relies_on_figure_description: bool = False
    warnings: list[WarningInfo] = Field(default_factory=list)
    clarification_question: str | None = None

    @model_validator(mode="after")
    def _layer_consistency(self) -> Statement:
        if self.layer == StatementLayer.FACT:
            if self.narrative is not None:
                raise ValueError("layer=fact must not carry narrative analysis.")
        else:
            if self.narrative is None:
                raise ValueError("layer=narrative must carry narrative analysis.")
            if not self.narrative.framing_summary.strip():
                raise ValueError("narrative framing_summary must not be empty.")
            if self.verdict is not None:
                raise ValueError("layer=narrative must not carry a verdict.")
            if self.verdict_rationale is not None:
                raise ValueError("layer=narrative must not carry a verdict rationale.")
            if self.checkworthy:
                raise ValueError("layer=narrative must not be checkworthy.")
        if self.checkworthy and self.kind in {
            StatementKind.OPINION,
            StatementKind.RHETORIC,
            StatementKind.NORMATIVE,
        }:
            raise ValueError("opinion, rhetoric and normative are never checkworthy.")
        return self


class Contradiction(ApiModel):
    id: str
    statement_id: str
    supporting_evidence: list[str]
    refuting_evidence: list[str]
    scope_comparison: str
    detected_at: datetime


class ArgumentIssue(ApiModel):
    pattern: str
    statement_ids: list[str] = Field(default_factory=list)
    explanation: str
    evidence: list[str] = Field(default_factory=list)


class OutputModeration(ApiModel):
    checked: bool = False
    replaced: bool = False
    categories: list[str] = Field(default_factory=list)


class ModerationInfo(ApiModel):
    backend: str | None = None
    flagged: bool = False
    categories: list[str] = Field(default_factory=list)
    action: ModerationAction = ModerationAction.ALLOW
    output_moderation: OutputModeration = Field(default_factory=OutputModeration)


class PipelineInfo(ApiModel):
    software_version: str = __version__
    pipeline_version: str = "1"
    corpus_version: str
    config_hash: str
    interpretation_policy: InterpretationPolicy = InterpretationPolicy.CONTEXT_ONLY
    publisher_list_version: str | None = None
    embedding_model_id: str | None = None
    models: dict[str, str] = Field(default_factory=dict)
    prompt_versions: dict[str, str] = Field(default_factory=dict)


class InputInfo(ApiModel):
    type: Literal["text", "url", "file", "image"]
    text: str
    language: str | None = None
    url: HttpUrl = None
    file_name: str | None = None
    media_type: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None
    context: dict[str, Any] | None = None


class FactCheckResult(ApiModel):
    id: str
    job_id: str
    version: int = 1
    previous_version_id: str | None = None
    status: ResultStatus
    preliminary: bool = False
    turn_type: TurnType = TurnType.NEW_CLAIM
    input: InputInfo
    detected_language: str
    response_language: str
    include_narratives: bool = False
    overall_verdict: Verdict | None = None
    overall_explanation: str | None = None
    statements: list[Statement] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    argument_issues: list[ArgumentIssue] = Field(default_factory=list)
    clarification_questions: list[str] = Field(default_factory=list)
    unverified_leads: list[dict[str, Any]] = Field(default_factory=list)
    moderation: ModerationInfo = Field(default_factory=ModerationInfo)
    warnings: list[WarningInfo] = Field(default_factory=list)
    pipeline: PipelineInfo
    created_at: datetime
    completed_at: datetime | None = None


class ConsistencyInfo(ApiModel):
    passed: bool
    attempts: int = 1
    fallback: bool = False
    checks: list[str] = Field(default_factory=list)


class Rendering(ApiModel):
    persona_id: str
    persona_version: int = 1
    model_id: str | None = None
    language: str
    format: str = "persona"
    text: str
    citations_used: list[str] = Field(default_factory=list)
    consistency: ConsistencyInfo
    created_at: datetime


class KeyEvidence(ApiModel):
    citation: str
    publisher: str
    publication_date: date | None = None
    url: HttpUrl = None


class CompactReport(ApiModel):
    result_id: str
    version: int = 1
    preliminary: bool = False
    verdict: Verdict | None
    verdict_label: str
    bottom_line: str
    missing_contexts: list[str] = Field(default_factory=list)
    key_evidence: list[KeyEvidence] = Field(default_factory=list)
    report_url: str
    language: str
    warnings: list[WarningInfo] = Field(default_factory=list)


class CheckResponse(ApiModel):
    result: FactCheckResult
    rendering: Rendering | None = None
    compact: CompactReport | None = None


class Job(ApiModel):
    id: str
    kind: str = "check"
    state: JobState
    progress: float = 0.0
    result_id: str | None = None
    batch_id: str | None = None
    document_id: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    poll_after_ms: int = 800
    events_url: str
    error: dict[str, Any] | None = None


class JobAccepted(ApiModel):
    job: Job
    poll_after_ms: int = 800


class JobEnvelope(ApiModel):
    job: Job
    result: CheckResponse | None = None


class ContextMessage(RequestModel):
    role: Literal["user", "assistant", "system"]
    content: str = Field(max_length=20_000)


class CheckInput(RequestModel):
    type: Literal["text", "url", "file", "image"] = "text"
    text: str | None = None
    url: str | None = None
    language: str | None = None


class CheckRequest(RequestModel):
    input: CheckInput
    context: list[ContextMessage] = Field(default_factory=list)
    turn_type: TurnType | None = None
    mode: Literal["async", "sync"] = "async"
    fast: bool = False
    persona_id: str | None = None
    render_model_id: str | None = None
    output_format: OutputFormat = OutputFormat.SUBSTANCE
    response_language: str | None = None
    include_passages: bool = True
    include_narratives: bool = False
    domain_hint: list[str] = Field(default_factory=list)


class FederationKeyInfo(ApiModel):
    """One published instance signing key (PROTOCOL §17.2)."""

    kid: str
    alg: str = "Ed25519"
    public_key: str
    created_at: datetime
    retired_at: datetime | None = None


class FederationInfo(ApiModel):
    protocol_version: str
    keys: list[FederationKeyInfo] = Field(default_factory=list)


class InstanceInfo(ApiModel):
    instance_id: str
    name: str
    organization: str | None = None
    contact: str | None = None
    protocol_version: str = "fcp/1"
    software_version: str = __version__
    setup_complete: bool
    capabilities: list[str] = Field(default_factory=list)
    corpus_version: str
    document_count: int
    supported_response_languages: list[str] = Field(default_factory=list)
    supported_corpus_languages: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    features: dict[str, bool] = Field(default_factory=dict)
    federation: FederationInfo | None = None


class SetupProviderConfigured(ApiModel):
    """A provider the wizard has probed, with the model ids it listed.

    The models step offers these ids as choices; the list survives a reload because a
    provider that answered once must not have to be tested again to pick its models.
    """

    name: str
    base_url: str
    is_local: bool
    models: list[str] = Field(default_factory=list)
    # The key itself is never returned; the form only learns that one is stored.
    has_key: bool = False


class SetupOrganizationConfigured(ApiModel):
    """The organization step's saved values, so a revisited form is prefilled."""

    name: str
    organization: str | None = None
    contact: str | None = None
    overview_public: bool = False
    monthly_budget_usd: float | None = None
    # NULL means the instance never saved the setting, i.e. the default B applies.
    gate_min_quality: SourceGrade | None = None
    # The stored mode, off unless the wizard or the console enabled it (D155).
    direct_index_enabled: bool = False


class SetupAssignedModels(ApiModel):
    """The model names the models step last saved, so a revisited form is prefilled."""

    chat_model: str
    embedding_model: str
    multilingual: bool = True


class SetupEmbeddingTestRequest(RequestModel):
    model: str = Field(min_length=1, max_length=200)
    multilingual: bool = True


class SetupEmbeddingTest(ApiModel):
    """The last embedding test of the setup wizard.

    ``passed`` is true only when the provider returned a usable vector of exactly
    ``EMBEDDING_DIM`` (and, for a multilingual corpus, the cross-lingual check held). The
    models step accepts a model only while a passing test for that exact name and setting
    is stored; the status echoes it so the form can show the result after a reload.
    """

    model: str
    multilingual: bool
    passed: bool
    dimension: int | None = None
    detail: str = ""
    tested_at: datetime


class SetupStatus(ApiModel):
    started: bool
    complete: bool
    setup_token_required: bool
    steps: dict[str, bool] = Field(default_factory=dict)
    next_step: str | None = None
    instance: dict[str, Any] | None = None
    # The dimension is fixed by EMBEDDING_DIM for the corpus; the wizard prefills it so
    # an operator does not have to retype a value it refuses to change.
    embedding_dim: int | None = None
    chat_provider: SetupProviderConfigured | None = None
    embedding_provider: SetupProviderConfigured | None = None
    organization_setup: SetupOrganizationConfigured | None = None
    assigned_models: SetupAssignedModels | None = None
    embedding_test: SetupEmbeddingTest | None = None


class SetupAdminRequest(RequestModel):
    token: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=1, max_length=500)
    display_name: str = Field(min_length=1, max_length=200)


class SetupAdminCreated(ApiModel):
    user_id: str
    email: str
    totp_secret: str
    provisioning_uri: str


class SetupTotpRequest(RequestModel):
    token: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=6, max_length=64)


class SetupTotpConfirmed(ApiModel):
    recovery_codes: list[str]


class SetupOrganizationRequest(RequestModel):
    name: str = Field(min_length=1, max_length=200)
    organization: str | None = Field(default=None, max_length=200)
    contact: str | None = Field(default=None, max_length=200)
    overview_public: bool = False
    monthly_budget_usd: float | None = Field(default=None, gt=0, le=1_000_000)
    # Omitted keeps the instance at B and writes nothing; existing clients stay valid.
    gate_min_quality: SourceGrade | None = None
    # Omitted keeps the mode off and writes nothing, so older clients stay valid.
    direct_index_enabled: bool | None = None


class SetupProviderRequest(RequestModel):
    name: str = Field(min_length=1, max_length=200)
    base_url: str = Field(min_length=8, max_length=500)
    api_key: str | None = Field(default=None, max_length=500)
    is_local: bool = False
    use: Literal["chat", "embedding"] = "chat"


class SetupProviderTested(ApiModel):
    provider_id: str
    models: list[str] = Field(default_factory=list)
    tested_at: datetime


class SetupModelsRequest(RequestModel):
    chat_model: str = Field(min_length=1, max_length=200)
    embedding_model: str = Field(min_length=1, max_length=200)
    embedding_dim: int | None = Field(default=None, ge=1, le=8192)
    multilingual: bool = True


class SetupModelsAssigned(ApiModel):
    aliases: list[str]
    chat_model: str
    embedding_model: str


class SetupModerationTest(ApiModel):
    backend: str
    flagged: bool
    categories: list[str] = Field(default_factory=list)


class SetupCompleted(ApiModel):
    complete: bool
    instance_id: str


class ProviderInfo(ApiModel):
    id: str
    name: str
    base_url: str
    is_local: bool
    enabled: bool
    has_key: bool
    created_at: datetime


class ProviderCreate(RequestModel):
    name: str = Field(min_length=1, max_length=200)
    base_url: str = Field(min_length=8, max_length=500)
    api_key: str | None = Field(default=None, max_length=500)
    is_local: bool = False
    test_connection: bool = True


class ProviderUpdate(RequestModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    base_url: str | None = Field(default=None, min_length=8, max_length=500)
    api_key: str | None = Field(default=None, max_length=500)
    is_local: bool | None = None
    enabled: bool | None = None


class ProviderCreated(ApiModel):
    provider: ProviderInfo
    models: list[str] = Field(default_factory=list)


class ProviderTestResult(ApiModel):
    provider_id: str
    reachable: bool
    models: list[str] = Field(default_factory=list)
    latency_ms: int = 0


class ModelInfo(ApiModel):
    id: str
    provider_id: str
    model_name: str
    gateway_alias: str | None = None
    source_model_id: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    tested_capabilities: list[str] = Field(default_factory=list)
    context_window: int | None = None
    embedding_dim: int | None = None
    multilingual: bool = False
    is_local: bool = False
    enabled: bool = True
    input_cost_per_mtok: float = 0.0
    output_cost_per_mtok: float = 0.0
    created_at: datetime


class ModelCreate(RequestModel):
    provider_id: str = Field(min_length=1, max_length=64)
    model_name: str = Field(min_length=1, max_length=200)
    capabilities: list[str] = Field(default_factory=list)
    context_window: int | None = Field(default=None, ge=1)
    embedding_dim: int | None = Field(default=None, ge=1, le=8192)
    multilingual: bool = False
    input_cost_per_mtok: float = Field(default=0.0, ge=0)
    output_cost_per_mtok: float = Field(default=0.0, ge=0)


class ModelUpdate(RequestModel):
    capabilities: list[str] | None = None
    context_window: int | None = Field(default=None, ge=1)
    embedding_dim: int | None = Field(default=None, ge=1, le=8192)
    multilingual: bool | None = None
    enabled: bool | None = None
    input_cost_per_mtok: float | None = Field(default=None, ge=0)
    output_cost_per_mtok: float | None = Field(default=None, ge=0)


class CapabilityProbeRequest(RequestModel):
    capabilities: list[str] = Field(default_factory=list)


class CapabilityTestInfo(ApiModel):
    capability: str
    status: str
    detail: str = ""
    dimension: int | None = None
    latency_ms: int = 0
    tested_at: datetime


class CapabilityProbeReport(ApiModel):
    model_id: str
    results: list[CapabilityTestInfo] = Field(default_factory=list)


class RoleInfo(ApiModel):
    alias: str
    label: str
    required_capabilities: list[str] = Field(default_factory=list)
    min_context: int | None = None
    multilingual: bool = False
    embedding_dim: int | None = None
    model: ModelInfo | None = None
    suitable: bool = False
    reasons: list[str] = Field(default_factory=list)


class RoleAssignment(ApiModel):
    model_id: str = Field(min_length=1, max_length=64)


class DataFlowPolicy(ApiModel):
    allow_external: bool = True
    fallback_alias: str | None = None


class FourEyesStatus(ApiModel):
    enabled: bool
    source: Literal["instance", "environment"]


class FourEyesRequest(RequestModel):
    enabled: bool


class GatePolicy(ApiModel):
    """The effective gate minimum and who last saved it (PROTOCOL §2.5, D145)."""

    min_quality: SourceGrade
    default_min_quality: SourceGrade = "B"
    updated_at: datetime | None = None
    updated_by: str | None = None


class GatePolicyRequest(RequestModel):
    min_quality: SourceGrade
    # Stored in the audit row only; the response never echoes it.
    note: str | None = Field(default=None, max_length=500)


class InterpretationPolicyState(ApiModel):
    """The instance policy for documents whose role is interpretation."""

    policy: InterpretationPolicy
    default_policy: InterpretationPolicy = InterpretationPolicy.CONTEXT_ONLY
    updated_at: datetime | None = None
    updated_by: str | None = None


class InterpretationPolicyRequest(RequestModel):
    policy: InterpretationPolicy
    note: str | None = Field(default=None, max_length=500)


class DirectIndexPolicy(ApiModel):
    """The stored direct indexing mode and its effective value (PROTOCOL §8.5, D155)."""

    enabled: bool
    effective: bool
    suspended_reason: Literal["four_eyes"] | None = None
    updated_at: datetime | None = None
    updated_by: str | None = None


class DirectIndexPolicyRequest(RequestModel):
    enabled: bool
    # Stored in the audit row only; the response never echoes it.
    note: str | None = Field(default=None, max_length=500)


class DirectIndexDecision(ApiModel):
    """Whether a submission was approved at upload, and the first condition that stopped it."""

    applied: bool
    reason: str | None = None


class BackupStatus(ApiModel):
    last_backup_at: datetime | None = None
    documents: int | None = None
    users: int | None = None
    raw_versions: int | None = None
    raw_bytes: int | None = None
    git_commit: str | None = None
    sha256: str | None = None


class RoleBudgets(ApiModel):
    roles: dict[str, float] = Field(default_factory=dict)


class RetentionStatus(ApiModel):
    context_retention_days: int
    job_event_retention_days: int
    job_retention_days: int
    usage_event_retention_days: int
    audit_retention_days: int
    contexts_due: int
    job_events_due: int
    jobs_due: int
    job_payloads_due: int
    usage_events_due: int
    audit_entries_due: int
    last_run_at: datetime | None = None
    last_run: dict[str, Any] | None = None


class RetentionRunRequest(RequestModel):
    dry_run: bool = False


class RetentionRunResult(ApiModel):
    contexts_redacted: int
    job_events_deleted: int
    jobs_deleted: int
    job_payloads_redacted: int
    usage_events_rolled_up: int
    usage_events_deleted: int
    audit_entries_deleted: int
    dry_run: bool


class PublisherOverride(RequestModel):
    key: str = Field(min_length=1, max_length=200)
    grade: Literal["A", "B", "C", "D"] | None = None
    disputed: bool | None = None
    note: str | None = Field(default=None, max_length=300)


class PublisherOverridesRequest(RequestModel):
    entries: list[PublisherOverride] = Field(default_factory=list)


class PublisherEntryInfo(ApiModel):
    key: str
    publisher: str | None = None
    grade: str
    disputed: bool = False
    overridden: bool = False


class PublisherListInfo(ApiModel):
    version: str
    effective_version: str
    entries: list[PublisherEntryInfo] = Field(default_factory=list)
    overrides: list[dict[str, Any]] = Field(default_factory=list)


class PublisherDiffEntry(ApiModel):
    key: str
    publisher: str | None = None
    field: str
    shipped: Any = None
    local: Any = None


class PublisherResolveRequest(RequestModel):
    publisher: str | None = Field(default=None, max_length=300)
    url: str | None = Field(default=None, max_length=2000)
    doi: str | None = Field(default=None, max_length=300)


class PublisherResolveResponse(ApiModel):
    grade: str
    basis: SourceQualityBasis
    effective_version: str


class PublisherImpactEntry(ApiModel):
    cache_id: str
    result_id: str
    created_at: str
    publishers: list[str] = Field(default_factory=list)


class PersonaInfo(ApiModel):
    id: str
    name: str
    version: int
    enabled: bool = True
    custom: bool = False
    overridden: bool = False
    address_mode: str = "direct"
    tone: str = ""
    didactics: str = "answer"
    moral_framing: bool = False
    verdict_in_text: bool = False
    substance_display: str = "expanded"
    max_words: int = 180
    rules: list[str] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    checks: list[str] = Field(default_factory=list)
    test_issues: list[str] = Field(default_factory=list)


class PersonaWrite(RequestModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    enabled: bool | None = None
    address_mode: Literal["direct", "impersonal"] | None = None
    tone: str | None = Field(default=None, max_length=1000)
    didactics: Literal["answer", "socratic"] | None = None
    moral_framing: bool | None = None
    verdict_in_text: bool | None = None
    substance_display: Literal["expanded", "compact"] | None = None
    max_words: int | None = Field(default=None, ge=40, le=1000)
    rules: list[str] | None = None
    forbidden: list[str] | None = None
    checks: list[str] | None = None
    example_output: str | None = Field(default=None, max_length=10_000)
    override_test: bool = False


class PersonaPreviewRequest(RequestModel):
    language: str | None = None


class PersonaPreviewResponse(ApiModel):
    persona_id: str
    persona_name: str
    persona_version: int = 1
    language: str
    sample_claim: str
    text: str
    format: str = "persona"
    model_id: str | None = None
    consistency: ConsistencyInfo
    warnings: list[WarningInfo] = Field(default_factory=list)


class MethodologySummary(ApiModel):
    patterns_version: str
    version: int = 0
    checklists: list[dict[str, Any]] = Field(default_factory=list)
    patterns: list[dict[str, Any]] = Field(default_factory=list)
    overrides: dict[str, Any] = Field(default_factory=dict)


class PatternOverrideRequest(RequestModel):
    name: str | None = Field(default=None, max_length=200)
    definition: str | None = Field(default=None, max_length=4000)
    mechanism: str | None = Field(default=None, max_length=4000)


class ConfounderOverride(RequestModel):
    id: str = Field(min_length=1, max_length=100)
    label: str | None = Field(default=None, max_length=500)
    retrieval_hint: str | None = Field(default=None, max_length=500)
    retrieval_hint_de: str | None = Field(default=None, max_length=500)


class ChecklistOverrideRequest(RequestModel):
    staleness_days: int | None = Field(default=None, ge=30, le=3650)
    confounders: list[ConfounderOverride] | None = None


class ModerationTestRequest(RequestModel):
    confirm: bool = False


class ModerationTestResult(ApiModel):
    backend: str
    flagged: bool = False
    categories: list[str] = Field(default_factory=list)


class ReindexRequest(RequestModel):
    confirm: bool = False
    reason: str | None = Field(default=None, max_length=500)


class ReindexAccepted(ApiModel):
    job_id: str
    documents: int
    embedding_model_id: str | None = None
    model_changed: bool = False


class ReindexStatus(ApiModel):
    job_id: str
    state: str
    progress: float = 0.0
    documents: int = 0
    error: dict[str, Any] | None = None


class UsageSummary(ApiModel):
    period: dict[str, str]
    currency: str = "USD"
    totals: dict[str, Any]
    cards: dict[str, int] = Field(default_factory=dict)
    series: list[dict[str, Any]] = Field(default_factory=list)
    breakdowns: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)


class UsageMe(ApiModel):
    period: dict[str, str]
    currency: str = "USD"
    requests: dict[str, Any]
    checks: dict[str, Any]
    llm: dict[str, Any]
    limits: dict[str, Any]
    budget: dict[str, Any]
    rejected: dict[str, int]


class OpenAIModelCard(ApiModel):
    id: str
    object: str = "model"
    created: int
    owned_by: str = "fact-spreader"
    factcheck: dict[str, Any] = Field(default_factory=dict)


class OpenAIModelList(ApiModel):
    object: str = "list"
    data: list[OpenAIModelCard]


class ArchiveEntry(ApiModel):
    result_id: str
    claim_text: str
    language: str
    overall_verdict: Verdict | None = None
    topics: list[str] = Field(default_factory=list)
    domain_tags: list[str] = Field(default_factory=list)
    created_at: datetime
    preliminary: bool = False
    has_contradiction: bool = False
    submitted_by: str | None = None


class DeviceInfo(ApiModel):
    id: str
    name: str
    permissions: list[str] = Field(default_factory=list)
    created_at: datetime
    last_seen_at: datetime | None = None
    revoked_at: datetime | None = None


class DeviceCreated(ApiModel):
    device: DeviceInfo
    token: str


class DeviceCreate(RequestModel):
    name: str = Field(min_length=1, max_length=200)
    permissions: list[str] = Field(default_factory=lambda: ["claims:submit"])


class ApiKeyInfo(ApiModel):
    id: str
    name: str
    key_prefix: str
    permissions: list[str] = Field(default_factory=list)
    requests_per_day: int | None = None
    text_chars: int | None = None
    max_file_bytes: int | None = None
    max_batch_files: int | None = None
    llm_budget_usd: float | None = None
    spent_usd: float = 0.0
    remaining_usd: float | None = None
    created_at: datetime
    last_used_at: datetime | None = None
    expires_at: datetime | None = None
    revoked_at: datetime | None = None


class ApiKeyCreated(ApiModel):
    key: ApiKeyInfo
    token: str


class ApiKeyCreate(RequestModel):
    name: str = Field(min_length=1, max_length=200)
    permissions: list[str] | None = None
    expires_at: datetime | None = None
    requests_per_day: int | None = Field(default=None, ge=1)
    text_chars: int | None = Field(default=None, ge=1)
    max_file_bytes: int | None = Field(default=None, ge=1)
    max_batch_files: int | None = Field(default=None, ge=1)
    llm_budget_usd: float | None = Field(default=None, gt=0, le=1_000_000)


class RecheckRequest(RequestModel):
    reason: Literal["corpus_changed", "manual"] = "manual"
    fast: bool = False


class FeedbackRequest(RequestModel):
    kind: Literal["helpful", "unhelpful", "incorrect"]
    comment: str | None = Field(default=None, max_length=500)


class ResearchFilters(RequestModel):
    start: date | None = Field(default=None, alias="from")
    end: date | None = Field(default=None, alias="to")
    domains: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    min_source_quality: str | None = None


class ResearchRequest(RequestModel):
    query: str = Field(min_length=1, max_length=2000)
    response_language: str | None = None
    filters: ResearchFilters = Field(default_factory=ResearchFilters)
    summary: bool = False
    limit: int = Field(default=20, ge=1, le=50)


class ResearchPassage(ApiModel):
    evidence_id: str
    passage: str
    passage_language: str
    passage_translation: PassageTranslation | None = None
    locator: str | None = None
    score: float = 0.0
    figure: FigureInfo | None = None


class ResearchDocumentSummary(ApiModel):
    id: str
    title: str
    publisher: str
    publication_date: date | None = None
    source_quality: str
    document_role: DocumentRole = DocumentRole.EVIDENCE
    language: str
    url: HttpUrl = None
    license: str | None = None
    redistribution: str = "metadata_only"


class ResearchDocument(ApiModel):
    document: ResearchDocumentSummary
    passages: list[ResearchPassage] = Field(default_factory=list)


class ResearchClaim(ApiModel):
    result_id: str
    claim_text: str
    verdict: Verdict | None = None
    created_at: datetime
    excerpt: str = ""


class SummaryCitation(ApiModel):
    sentence: int
    evidence_ids: list[str] = Field(default_factory=list)


class ResearchSummary(ApiModel):
    text: str
    language: str
    citations: list[SummaryCitation] = Field(default_factory=list)
    consistency: ConsistencyInfo
    model_id: str | None = None
    created_at: datetime


class ResearchResponse(ApiModel):
    query: str
    detected_language: str
    response_language: str
    documents: list[ResearchDocument] = Field(default_factory=list)
    claims: list[ResearchClaim] = Field(default_factory=list)
    summary: ResearchSummary | None = None
    warnings: list[WarningInfo] = Field(default_factory=list)
    took_ms: int = 0
    gaps_recorded: bool = False


class RawRetrievalRequest(RequestModel):
    query: str = Field(min_length=1, max_length=2000)
    mode: RawRetrievalMode = "mix"
    top_k: int | None = Field(default=None, ge=1, le=100)
    chunk_top_k: int | None = Field(default=None, ge=1, le=100)
    include_graph: bool = True


class RawRetrievalChunk(ApiModel):
    chunk_id: str | None = None
    reference_id: str | None = None
    content: str
    file_path: str | None = None
    score: float | None = None
    order: int | None = None


class RawRetrievalDocumentSummary(ApiModel):
    id: str
    version: int
    title: str
    publisher: str
    publication_date: date | None = None
    source_quality: str
    document_role: DocumentRole = DocumentRole.EVIDENCE
    language: str
    url: HttpUrl = None
    license: str | None = None
    redistribution: str = "metadata_only"


class RawRetrievalDocument(ApiModel):
    document: RawRetrievalDocumentSummary
    chunks: list[RawRetrievalChunk] = Field(default_factory=list)


class RawRetrievalRelevance(ApiModel):
    """The relevance cut applied to LightRAG's candidates, the same one a check applies."""

    floor: float
    margin: float
    top_score: float | None = None
    cut_chunks: int = 0
    cut_entities: int = 0
    cut_relationships: int = 0


class RawRetrievalResponse(ApiModel):
    query: str
    mode: RawRetrievalMode
    top_k: int
    chunk_top_k: int
    relevance: RawRetrievalRelevance
    documents: list[RawRetrievalDocument] = Field(default_factory=list)
    entities: list[dict[str, Any]] = Field(default_factory=list)
    relationships: list[dict[str, Any]] = Field(default_factory=list)
    returned_chunks: int = 0
    dropped_chunks: int = 0
    returned_entities: int = 0
    dropped_entities: int = 0
    returned_relationships: int = 0
    dropped_relationships: int = 0
    took_ms: int = 0


class LightRAGQueryRequest(BaseModel):
    """LightRAG-compatible ``POST /query`` body (PROTOCOL §5.5).

    Extra LightRAG query options are ignored instead of rejected so stock LightRAG
    clients can point at this instance without changing their request payload.
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    query: str = Field(min_length=1, max_length=50_000)
    mode: RawRetrievalMode = "mix"
    top_k: int | None = Field(default=None, ge=1, le=100)
    chunk_top_k: int | None = Field(default=None, ge=1, le=100)


class LightRAGQueryResponse(ApiModel):
    response: str


class DocumentWarning(ApiModel):
    code: str
    message: str


class DocumentFigure(ApiModel):
    id: str
    page: int | None = None
    number: str | None = None
    caption: str | None = None
    description: str | None = None
    description_source: str = "vision"
    description_model_id: str | None = None
    editor_checked: bool = False
    editor_checked_by: str | None = None
    created_at: datetime | None = None
    image_url: str | None = None


class PeerSummary(ApiModel):
    """The peer's generated description of an imported document (PROTOCOL §3.10)."""

    text: str
    kind: str = "generated_summary"
    language: str | None = None
    model_id: str | None = None


class DocumentApproval(ApiModel):
    approved_at: datetime
    approved_by: str
    note: str | None = None
    # `editor` for a local approval, `peer_adoption` for an import approved by the peer's
    # `approval_mode = auto` policy (D106).
    method: str = "editor"
    peer_instance_id: str | None = None


class ExtractionInfo(ApiModel):
    engine: str = "unknown"
    version: str | None = None
    fallback: bool = False
    main_content_flag: bool | None = None
    recovered_blocks: int = 0
    tables: int = 0
    tables_appended: int = 0
    figures: int = 0
    reason: str | None = None


class DocumentInfo(ApiModel):
    id: str
    version: int = 1
    content_hash: str
    title: str
    publisher: str
    authors: list[str] = Field(default_factory=list)
    publication_date: date | None = None
    url: HttpUrl = None
    doi: str | None = None
    dataset_id: str | None = None
    source_quality: str
    source_quality_basis: dict[str, Any] = Field(default_factory=dict)
    document_role: DocumentRole = DocumentRole.EVIDENCE
    domain_tags: list[str] = Field(default_factory=list)
    language: str
    license: str | None = None
    redistribution: str = "metadata_only"
    curator_organization: str | None = None
    origin_instance_id: str
    origin_document_id: str
    # NULL for a locally owned document; set by the federation import (PROTOCOL §3.10).
    origin_version: int | None = None
    via_instance_id: str | None = None
    peer_approved_at: datetime | None = None
    peer_summary: PeerSummary | None = None
    provenance_chain: list[dict[str, Any]] = Field(default_factory=list)
    content_type: str = "text/markdown"
    size_bytes: int = 0
    state: str
    warnings: list[DocumentWarning] = Field(default_factory=list)
    duplicate_of: str | None = None
    submitted_by: str | None = None
    approval: DocumentApproval | None = None
    figures: list[DocumentFigure] = Field(default_factory=list)
    extraction: ExtractionInfo | None = None
    approval_preselected: bool = False
    created_at: datetime
    updated_at: datetime
    deleted: bool = False


class FederationDocumentApproval(ApiModel):
    """The exported approval context; the approving person is never transferred."""

    approved_at: datetime
    note: str | None = None
    method: Literal["editor", "peer_adoption"] = "editor"
    peer_instance_id: str | None = None


class FederationDocument(ApiModel):
    """A document as served to a peer: no submitter and no approver identity.

    It mirrors ``DocumentInfo`` but omits the fields a peer must never receive; a smaller
    export model is clearer than hiding fields at serialization time.
    """

    id: str
    version: int = 1
    content_hash: str
    title: str
    publisher: str
    authors: list[str] = Field(default_factory=list)
    publication_date: date | None = None
    url: HttpUrl = None
    doi: str | None = None
    dataset_id: str | None = None
    source_quality: str
    source_quality_basis: dict[str, Any] = Field(default_factory=dict)
    document_role: DocumentRole = DocumentRole.EVIDENCE
    domain_tags: list[str] = Field(default_factory=list)
    language: str
    license: str | None = None
    redistribution: str = "metadata_only"
    curator_organization: str | None = None
    origin_instance_id: str
    origin_document_id: str
    origin_version: int | None = None
    via_instance_id: str | None = None
    peer_approved_at: datetime | None = None
    peer_summary: PeerSummary | None = None
    content_type: str = "text/markdown"
    size_bytes: int = 0
    state: str
    warnings: list[DocumentWarning] = Field(default_factory=list)
    duplicate_of: str | None = None
    submitted_by: str | None = None
    approval: FederationDocumentApproval | None = None
    figures: list[DocumentFigure] = Field(default_factory=list)
    extraction: ExtractionInfo | None = None
    approval_preselected: bool = False
    created_at: datetime
    updated_at: datetime
    deleted: bool = False


class FederationContent(ApiModel):
    mode: Literal["metadata_only", "excerpt", "full_text"]
    markdown: str | None = None
    sha256: str | None = None
    truncated: bool = False
    figures_omitted: bool = False


class FederationSummary(ApiModel):
    text: str
    kind: Literal["generated_summary"] = "generated_summary"
    language: str
    model_id: str


class FederationBundleApproval(ApiModel):
    instance_id: str
    approved_at: datetime
    method: Literal["editor", "peer_adoption"]
    license_confirmed: bool
    redistribution: str


class FederationProvenance(ApiModel):
    instance_id: str
    approved_at: datetime | None = None


class FederationBundle(ApiModel):
    document: FederationDocument
    content: FederationContent
    summary: FederationSummary | None = None
    approval: FederationBundleApproval
    provenance_chain: list[FederationProvenance] = Field(default_factory=list)
    warnings: list[DocumentWarning] = Field(default_factory=list)


class FederationManifestPolicy(ApiModel):
    summary_max_words: int = 150
    summary_max_ratio: float = 0.25
    summary_max_verbatim_chars: int = 25
    excerpt_max_chars: int = 1500
    excerpt_max_ratio: float = 0.10
    max_page_size: int = 200
    rate_limit_per_minute: int = 300


class FederationManifest(ApiModel):
    instance_id: str
    protocol_version: str
    corpus_version: str
    document_count: int
    policy: FederationManifestPolicy


class FederationChange(ApiModel):
    seq: int
    document_id: str
    version: int
    state: str
    document_role: DocumentRole = DocumentRole.EVIDENCE
    license: str | None = None
    redistribution: str = "metadata_only"
    content_hash: str | None = None
    changed_at: datetime
    deleted: bool = False


class FederationChangesPage(ApiModel):
    data: list[FederationChange] = Field(default_factory=list)
    next_cursor: str | None = None
    has_more: bool = False


class DocumentMetadata(RequestModel):
    title: str | None = None
    publisher: str | None = None
    authors: list[str] = Field(default_factory=list)
    publication_date: date | None = None
    url: str | None = None
    doi: str | None = None
    dataset_id: str | None = None
    license: str | None = None
    redistribution: str | None = None
    domain_tags: list[str] = Field(default_factory=list)
    language: str | None = None
    source_quality_override: str | None = None
    document_role: DocumentRole = DocumentRole.EVIDENCE

    @field_validator("url")
    @classmethod
    def _only_http_urls(cls, value: str | None) -> str | None:
        # A stored URL is rendered as an "Open source" link; javascript:/file:/data: must
        # never reach the client (finding M13).
        return safe_http_url(value)


class DocumentSubmitRequest(RequestModel):
    input: CheckInput
    metadata: DocumentMetadata = Field(default_factory=DocumentMetadata)
    batch_id: str | None = None
    force: bool = False
    # The submitter's explicit licence confirmation; direct indexing needs it (D155).
    license_confirmed: bool = False


class DocumentEstimate(ApiModel):
    pages: int = 0
    figures: int = 0
    vision_calls: int = 0
    estimated_usd: float = 0.0
    exceeds_budget: bool = False


class DocumentSubmitResponse(ApiModel):
    document: DocumentInfo
    job: Job
    estimate: DocumentEstimate
    duplicate_of: str | None = None
    # A null decision on an older client is never interpreted as an approval (PROTOCOL §8.1).
    direct_index: DirectIndexDecision | None = None


class ApprovalRequest(RequestModel):
    license_confirmed: bool = False
    redistribution: Literal["full_text", "excerpts_only", "metadata_only"]
    source_quality: SourceGrade
    note: str | None = None
    document_role: DocumentRole | None = None


class RejectRequest(RequestModel):
    reason: str = Field(min_length=1, max_length=1000)


class WithdrawRequest(RequestModel):
    reason: str = Field(min_length=1, max_length=1000)


class PurgeRequest(RequestModel):
    reason: str | None = Field(default=None, max_length=1000)


class FigureUpdateRequest(RequestModel):
    description: str = Field(min_length=1, max_length=5000)


class ReviewQueueFilters(ApiModel):
    """The review-queue filters, shared by the queue and its bulk actions (PROTOCOL §8.6).

    This model is both a query dependency and a request body, so it ignores unknown keys;
    the GET endpoint has its own ``limit`` parameter outside the filter object.
    """

    state: str | None = None
    warning_code: str | None = Field(default=None, max_length=100)
    q: str | None = None
    source_quality: str | None = None
    document_role: DocumentRole | None = None
    publisher: str | None = None
    language: str | None = None
    origin: Literal["local", "imported"] | None = None
    published_from: date | None = None
    published_to: date | None = None


class ReviewQueueResponse(ApiModel):
    data: list[DocumentInfo] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    # Filter-scoped totals, so the SPA can show returned-of-total instead of guessing
    # from the page size (PROTOCOL §8.6).
    total: int = 0
    returned: int = 0
    has_more: bool = False


class DocumentSelection(RequestModel):
    """One selector: explicit document ids, or every document matching the queue filters.

    A filtered selection is evaluated on the server, so it also covers documents the
    editorial list never loaded. ``expected_count`` pins the eligible count the caller
    previewed; a changed count is a ``409 selection_changed`` instead of acting on a set
    nobody reviewed.
    """

    document_ids: list[str] | None = Field(default=None, max_length=200)
    filters: ReviewQueueFilters | None = None
    expected_count: int | None = Field(default=None, ge=0)
    dry_run: bool = False

    @model_validator(mode="after")
    def _exactly_one_selector(self) -> DocumentSelection:
        if (self.document_ids is None) == (self.filters is None):
            raise ValueError("Provide exactly one of document_ids or filters.")
        if self.document_ids is not None and not self.document_ids:
            raise ValueError("document_ids must not be empty.")
        return self


class BulkQualityItem(ApiModel):
    document_id: str
    state: str | None = None
    source_quality: str | None = None
    previous_source_quality: str | None = None
    error: str | None = None


class BulkQualityResponse(ApiModel):
    matched: int = 0
    eligible: int = 0
    changed: int = 0
    skipped: int = 0
    skipped_reasons: dict[str, int] = Field(default_factory=dict)
    dry_run: bool = False
    results: list[BulkQualityItem] = Field(default_factory=list)


class BulkDeleteItem(ApiModel):
    document_id: str
    previous_state: str | None = None
    error: str | None = None


class BulkDeleteResponse(ApiModel):
    matched: int = 0
    eligible: int = 0
    deleted: int = 0
    skipped: int = 0
    skipped_reasons: dict[str, int] = Field(default_factory=dict)
    dry_run: bool = False
    results: list[BulkDeleteItem] = Field(default_factory=list)


class BulkActionSelector(RequestModel):
    """The two queue scopes: the loaded page's ids or every filter match.

    A preview resolves the selector once and stores the result. The confirmed action
    never re-evaluates these fields, so a document that starts matching later cannot join
    a set the editor already reviewed (PROTOCOL §8.8).
    """

    document_ids: list[str] | None = Field(default=None, max_length=200)
    filters: ReviewQueueFilters | None = None

    @model_validator(mode="after")
    def _exactly_one_scope(self) -> BulkActionSelector:
        if (self.document_ids is None) == (self.filters is None):
            raise ValueError("Provide exactly one of document_ids or filters.")
        if self.document_ids is not None and not self.document_ids:
            raise ValueError("document_ids must not be empty.")
        return self


class BulkDeleteSetting(RequestModel):
    kind: Literal["delete"] = "delete"


class BulkQualitySetting(RequestModel):
    kind: Literal["quality"] = "quality"
    source_quality: SourceGrade
    note: str | None = Field(default=None, max_length=1000)


class BulkRedistributionSetting(RequestModel):
    kind: Literal["redistribution"] = "redistribution"
    redistribution: Literal["full_text", "excerpts_only", "metadata_only"]
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A reason is required to change redistribution.")
        return value.strip()


BulkActionSetting = Annotated[
    BulkDeleteSetting | BulkQualitySetting | BulkRedistributionSetting,
    Field(discriminator="kind"),
]

BulkActionStatus = Literal[
    "preview", "queued", "running", "completed", "failed", "paused", "expired"
]
BulkActionMode = Literal["immediate", "background"]


class BulkActionError(ApiModel):
    code: str
    message: str


class BulkActionView(ApiModel):
    """One bulk-action snapshot and its durable progress.

    ``matched`` counts the selector, ``eligible`` is what the preview could change and
    ``skipped`` includes both documents the preview excluded and documents that stopped
    being eligible before their turn. ``changed + skipped + failed`` reaches ``matched``
    once terminal.
    """

    id: str
    action: BulkActionSetting
    status: BulkActionStatus
    mode: BulkActionMode
    matched: int = 0
    eligible: int = 0
    changed: int = 0
    skipped: int = 0
    failed: int = 0
    skipped_reasons: dict[str, int] = Field(default_factory=dict)
    filters: ReviewQueueFilters | None = None
    error: BulkActionError | None = None
    expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class BulkActionList(ApiModel):
    data: list[BulkActionView] = Field(default_factory=list)


class BulkActionPreviewRequest(RequestModel):
    selector: BulkActionSelector
    action: BulkActionSetting


class IndexingStatusItem(ApiModel):
    document_id: str
    title: str
    state: str
    job_id: str | None = None
    job_state: str | None = None
    attempts: int = 0
    error: dict[str, Any] | None = None
    started_at: datetime | None = None
    updated_at: datetime
    stale: bool = False


class IndexingStatusResponse(ApiModel):
    active: list[IndexingStatusItem] = Field(default_factory=list)
    aborted: list[IndexingStatusItem] = Field(default_factory=list)


class EditorContradiction(ApiModel):
    id: str
    statement_text: str
    result_ids: list[str] = Field(default_factory=list)
    supporting: list[dict[str, Any]] = Field(default_factory=list)
    refuting: list[dict[str, Any]] = Field(default_factory=list)
    state: str
    detected_at: datetime


class EditorGap(ApiModel):
    id: str
    normalized_topic: str
    query: str
    language: str
    topics: list[str] = Field(default_factory=list)
    frequency: int
    sample_result_ids: list[str] = Field(default_factory=list)
    state: str
    first_seen: datetime
    last_seen: datetime


class EditorStateRequest(RequestModel):
    state: str


class BatchCounts(ApiModel):
    total: int = 0
    ready: int = 0
    warning: int = 0
    duplicate: int = 0
    failed: int = 0
    # The corpus cohort (approved, indexing, indexed) and its directly approved subset.
    approved: int = 0
    direct_indexed: int = 0


class BatchFile(ApiModel):
    document_id: str
    filename: str
    state: str
    warnings: list[DocumentWarning] = Field(default_factory=list)
    # Set for a file the batch recognises as a duplicate, so the UI can jump to the
    # document that already holds the content (PROTOCOL §8.9).
    duplicate_of: str | None = None
    # True only for a file this batch approved directly under §8.5.
    direct_indexed: bool = False


class BatchInfo(ApiModel):
    id: str
    state: str
    counts: BatchCounts
    estimated_usd: float = 0.0
    actual_usd: float = 0.0
    budget_remaining_usd: float | None = None
    files: list[BatchFile] = Field(default_factory=list)
    warnings: list[DocumentWarning] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class BatchResponse(ApiModel):
    batch: BatchInfo


class BatchEstimateFile(ApiModel):
    filename: str
    size_bytes: int


class BatchEstimateResponse(ApiModel):
    estimate_usd: float
    budget_remaining_usd: float
    exceeds_budget: bool = False
    files: list[BatchEstimateFile] = Field(default_factory=list)
    warnings: list[DocumentWarning] = Field(default_factory=list)


class BatchSubmitRequest(RequestModel):
    metadata: DocumentMetadata = Field(default_factory=DocumentMetadata)
    overrides: dict[str, DocumentMetadata] = Field(default_factory=dict)
    urls: list[str] = Field(default_factory=list, max_length=100)
    force: bool = False
    accept_estimate: bool = False
    # One confirmation for the whole batch; per-file licence gaps still block that file.
    license_confirmed: bool = False


class BatchActionRequest(RequestModel):
    document_ids: list[str] = Field(default_factory=list)
    license_confirmed: bool = False
    redistribution: Literal["full_text", "excerpts_only", "metadata_only"] = "metadata_only"
    source_quality: SourceGrade
    note: str | None = None


class DocumentQualityRequest(RequestModel):
    source_quality: SourceGrade
    note: str | None = None


class DocumentRoleRequest(RequestModel):
    document_role: DocumentRole
    note: str | None = Field(default=None, max_length=500)


class BulkQualityRequest(DocumentSelection):
    source_quality: SourceGrade
    note: str | None = None


class BulkDeleteRequest(DocumentSelection):
    pass


class BatchRejectRequest(RequestModel):
    document_ids: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1, max_length=1000)


class GapRecheckRequest(RequestModel):
    limit: int = Field(default=10, ge=1, le=50)


class BatchRetryRequest(RequestModel):
    document_ids: list[str] = Field(default_factory=list)


class PermissionInfo(ApiModel):
    """One entry of the permission catalog (PROTOCOL §1.1).

    ``roles`` names the templates that grant the permission; ``totp_required`` lets the
    console warn before it grants a right that stays withheld until the account enrols.
    """

    name: str
    roles: list[str] = Field(default_factory=list)
    totp_required: bool = False


class PermissionCatalog(ApiModel):
    data: list[PermissionInfo] = Field(default_factory=list)


class UserInfo(ApiModel):
    id: str
    email: str
    display_name: str
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    effective_permissions: list[str] = Field(default_factory=list)
    denied_permissions: list[str] = Field(default_factory=list)
    requests_per_day: int | None = None
    text_chars: int | None = None
    max_file_bytes: int | None = None
    max_batch_files: int | None = None
    is_active: bool = True
    totp_enabled: bool = False
    llm_budget_usd: float = 15.0
    # Not a permission: no role template contains it and no account starts enabled (D155).
    direct_index_allowed: bool = False
    direct_index_allowed_by: str | None = None
    direct_index_allowed_at: datetime | None = None


class UserCreateRequest(RequestModel):
    email: str = Field(min_length=3, max_length=320)
    display_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=500)
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    llm_budget_usd: float | None = Field(default=None, gt=0, le=1_000_000)


class UserPasswordResetRequest(RequestModel):
    password: str = Field(min_length=1, max_length=500)


class UserUpdateRequest(RequestModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    roles: list[str] | None = None
    permissions: list[str] | None = None
    denied_permissions: list[str] | None = None
    requests_per_day: int | None = None
    text_chars: int | None = None
    max_file_bytes: int | None = None
    max_batch_files: int | None = None
    llm_budget_usd: float | None = Field(default=None, gt=0, le=1_000_000)
    is_active: bool | None = None
    # A change needs config:manage in addition to the route's users:manage; an unchanged
    # value is accepted from a delegated manager (PROTOCOL §8.5).
    direct_index_allowed: bool | None = None


class InstanceBudgetStatus(ApiModel):
    monthly_budget_usd: float
    spent_usd: float
    remaining_usd: float


class InstanceBudgetRequest(RequestModel):
    monthly_budget_usd: float = Field(gt=0, le=1_000_000)


class AuditEntry(ApiModel):
    id: str
    actor_id: str | None = None
    actor_type: str = "user"
    action: str
    object_type: str | None = None
    object_id: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AuditPage(ApiModel):
    items: list[AuditEntry] = Field(default_factory=list)
    total: int = 0
    limit: int = 50
    offset: int = 0


class OpsStatus(ApiModel):
    active_indexing: int = 0
    aborted_indexing: int = 0
    budget_remaining_usd: float = 0.0
    budget_low: bool = False


class FederationPeerKeyInfo(ApiModel):
    kid: str
    public_key: str
    fingerprint: str
    created_at: datetime
    retired_at: datetime | None = None


class FederationPeerInfo(ApiModel):
    id: str
    base_url: str
    instance_id: str
    name: str = ""
    status: str = "active"
    blocked_reason: str | None = None
    trust_cap: SourceGrade = "B"
    approval_mode: Literal["review", "auto"] = "review"
    approval_mode_by: str | None = None
    approval_mode_at: datetime | None = None
    # True when auto is configured but the effective four-eyes policy suspends it.
    auto_suspended: bool = False
    pull: bool = False
    serve: bool = False
    # The newest active key's fingerprint, for out-of-band confirmation.
    fingerprint: str | None = None
    keys: list[FederationPeerKeyInfo] = Field(default_factory=list)
    last_sync_at: datetime | None = None
    # The number of change rows already imported from this peer; null before the first sync.
    cursor_position: int | None = None
    consecutive_failures: int = 0
    last_error: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class FederationPeerCreate(RequestModel):
    base_url: str = Field(min_length=8, max_length=500)
    trust_cap: SourceGrade = "B"
    approval_mode: Literal["review", "auto"] = "review"
    pull: bool = False
    serve: bool = False
    expected_fingerprint: str | None = Field(default=None, max_length=200)


class FederationPeerUpdate(RequestModel):
    trust_cap: SourceGrade | None = None
    approval_mode: Literal["review", "auto"] | None = None
    pull: bool | None = None
    serve: bool | None = None
    # A typed confirmation is required for a policy change (PROTOCOL §17.9).
    note: str | None = Field(default=None, max_length=1000)


class FederationPeerList(ApiModel):
    data: list[FederationPeerInfo] = Field(default_factory=list)
    total: int = 0


class FederationSyncAccepted(ApiModel):
    job_id: str
    state: str = "queued"
    coalesced: bool = False


class FederationKeyRotation(ApiModel):
    new_key: FederationPeerKeyInfo
    previous_retired_at: datetime | None = None
