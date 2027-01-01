"""Operator configuration: providers, models, capability tests, roles and data flow.

Everything here requires ``config:manage``; provider keys are write-only. The role
assignment endpoint and the model list use the same rule from ``services.capabilities``.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import (
    AuditEntry,
    AuditPage,
    BackupStatus,
    CapabilityProbeReport,
    CapabilityProbeRequest,
    ChecklistOverrideRequest,
    DataFlowPolicy,
    DirectIndexPolicy,
    DirectIndexPolicyRequest,
    FourEyesRequest,
    FourEyesStatus,
    GatePolicy,
    GatePolicyRequest,
    InstanceBudgetRequest,
    InstanceBudgetStatus,
    InterpretationPolicyRequest,
    InterpretationPolicyState,
    MethodologySummary,
    ModelCreate,
    ModelInfo,
    ModelUpdate,
    ModerationTestRequest,
    ModerationTestResult,
    OpsStatus,
    PatternOverrideRequest,
    PersonaInfo,
    PersonaPreviewRequest,
    PersonaPreviewResponse,
    PersonaWrite,
    ProviderCreate,
    ProviderCreated,
    ProviderInfo,
    ProviderTestResult,
    ProviderUpdate,
    PublisherDiffEntry,
    PublisherEntryInfo,
    PublisherImpactEntry,
    PublisherListInfo,
    PublisherOverridesRequest,
    PublisherResolveRequest,
    PublisherResolveResponse,
    ReindexAccepted,
    ReindexRequest,
    ReindexStatus,
    RetentionRunRequest,
    RetentionRunResult,
    RetentionStatus,
    RoleAssignment,
    RoleBudgets,
    RoleInfo,
)
from app.core.errors import AppError
from app.db.models import AuditLog
from app.db.models import Job as JobRow
from app.db.session import get_session
from app.llm.client import LLMClient
from app.rendering import RenderingService
from app.rendering.sample import CLAIM as SAMPLE_CLAIM
from app.rendering.sample import sample_result
from app.services import (
    backup_status,
    direct_index,
    four_eyes,
    gate_policy,
    instance_budget,
    interpretation_policy,
    methodology_overrides,
    persona_overrides,
    publisher_overrides,
    registry,
    reindex,
    retention,
)
from app.services.auth import Principal, require_permission
from app.services.documents import indexing_status
from app.services.moderation import ModerationService
from app.services.personas import PersonaConfigError
from app.services.setup import SETUP_MODERATION_SAMPLE

router = APIRouter(prefix="/v1/config", tags=["config"])
ConfigManage = Annotated[Principal, Depends(require_permission("config:manage"))]
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get("/providers", response_model=list[ProviderInfo])
async def list_providers(principal: ConfigManage, session: SessionDep) -> list[ProviderInfo]:
    return await registry.list_providers(session)


@router.post("/providers", status_code=201, response_model=ProviderCreated)
async def create_provider(
    body: ProviderCreate,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> ProviderCreated:
    info, models = await registry.create_provider(
        session, request.app.state.settings, body, actor_id=principal.user_id
    )
    return ProviderCreated(provider=info, models=models)


@router.patch("/providers/{provider_id}", response_model=ProviderInfo)
async def update_provider(
    provider_id: str,
    body: ProviderUpdate,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> ProviderInfo:
    return await registry.update_provider(
        session,
        request.app.state.settings,
        provider_id,
        body,
        actor_id=principal.user_id,
    )


@router.delete("/providers/{provider_id}", status_code=204)
async def delete_provider(
    provider_id: str,
    principal: ConfigManage,
    session: SessionDep,
) -> None:
    await registry.delete_provider(session, provider_id, actor_id=principal.user_id)


@router.post("/providers/{provider_id}/test", response_model=ProviderTestResult)
async def test_provider(
    provider_id: str,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> ProviderTestResult:
    return await registry.test_provider(
        session, request.app.state.settings, provider_id, actor_id=principal.user_id
    )


@router.get("/models", response_model=list[ModelInfo])
async def list_models(principal: ConfigManage, session: SessionDep) -> list[ModelInfo]:
    return await registry.list_models(session)


@router.post("/models", status_code=201, response_model=ModelInfo)
async def create_model(
    body: ModelCreate,
    principal: ConfigManage,
    session: SessionDep,
) -> ModelInfo:
    return await registry.create_model(session, body, actor_id=principal.user_id)


@router.patch("/models/{model_id}", response_model=ModelInfo)
async def update_model(
    model_id: str,
    body: ModelUpdate,
    principal: ConfigManage,
    session: SessionDep,
) -> ModelInfo:
    return await registry.update_model(session, model_id, body, actor_id=principal.user_id)


@router.post("/models/{model_id}/probe", response_model=CapabilityProbeReport)
async def probe_model(
    model_id: str,
    body: CapabilityProbeRequest,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> CapabilityProbeReport:
    return await registry.probe_model(
        session,
        request.app.state.settings,
        model_id,
        body.capabilities,
        actor_id=principal.user_id,
    )


@router.get("/roles", response_model=list[RoleInfo])
async def list_roles(principal: ConfigManage, session: SessionDep) -> list[RoleInfo]:
    return await registry.role_infos(session)


@router.put("/roles/{alias}", response_model=RoleInfo)
async def assign_role(
    alias: str,
    body: RoleAssignment,
    principal: ConfigManage,
    session: SessionDep,
) -> RoleInfo:
    return await registry.assign_role(session, alias, body.model_id, actor_id=principal.user_id)


@router.get("/data-flow", response_model=DataFlowPolicy)
async def get_data_flow(principal: ConfigManage, session: SessionDep) -> DataFlowPolicy:
    return await registry.get_data_flow(session)


@router.put("/data-flow", response_model=DataFlowPolicy)
async def set_data_flow(
    body: DataFlowPolicy,
    principal: ConfigManage,
    session: SessionDep,
) -> DataFlowPolicy:
    return await registry.set_data_flow(session, body, actor_id=principal.user_id)


_AUDIT_DETAIL_DROP = ("password", "secret", "token", "hash")
_AUDIT_DETAIL_DROP_EXACT = {"key", "api_key"}


def _audit_detail(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if lowered in _AUDIT_DETAIL_DROP_EXACT or any(
                marker in lowered for marker in _AUDIT_DETAIL_DROP
            ):
                continue
            cleaned[str(key)] = _audit_detail(item)
        return cleaned
    if isinstance(value, list):
        return [_audit_detail(item) for item in value]
    return value


@router.get("/audit", response_model=AuditPage)
async def list_audit(
    principal: ConfigManage,
    session: SessionDep,
    action: str | None = None,
    actor_id: str | None = None,
    object_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> AuditPage:
    filters = _audit_filters(action, actor_id, object_type, since, until)
    total, rows = await _audit_rows(session, filters, limit=limit, offset=offset)
    return AuditPage(
        items=[_audit_entry(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/audit/export",
    responses={
        200: {
            "description": "The audit log as CSV or JSON, selected by the format parameter.",
            "content": {
                "text/csv": {"schema": {"type": "string"}},
                "application/json": {"schema": {"type": "object"}},
            },
        }
    },
)
async def export_audit(
    principal: ConfigManage,
    session: SessionDep,
    format: Literal["csv", "json"] = "csv",
    action: str | None = None,
    actor_id: str | None = None,
    object_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(5000, ge=1, le=10_000),
) -> Response:
    filters = _audit_filters(action, actor_id, object_type, since, until)
    total, rows = await _audit_rows(session, filters, limit=limit, offset=0)
    truncated = total > len(rows)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    headers = {
        "Content-Disposition": f'attachment; filename="audit-{stamp}.{format}"',
        "X-FS-Export-Truncated": "true" if truncated else "false",
    }
    if format == "json":
        payload = {
            "exported_at": datetime.now(UTC).isoformat(),
            "total": total,
            "truncated": truncated,
            "items": [_audit_entry(row).model_dump(mode="json") for row in rows],
        }
        return Response(
            content=json.dumps(payload, ensure_ascii=False),
            media_type="application/json",
            headers=headers,
        )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "created_at",
            "action",
            "actor_id",
            "actor_type",
            "object_type",
            "object_id",
            "detail",
        ]
    )
    for row in rows:
        entry = _audit_entry(row)
        writer.writerow(
            [
                entry.created_at.isoformat(),
                _csv_safe(entry.action),
                _csv_safe(entry.actor_id or ""),
                _csv_safe(entry.actor_type),
                _csv_safe(entry.object_type or ""),
                _csv_safe(entry.object_id or ""),
                _csv_safe(json.dumps(entry.detail, ensure_ascii=False)),
            ]
        )
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers=headers,
    )


def _audit_filters(
    action: str | None,
    actor_id: str | None,
    object_type: str | None,
    since: datetime | None,
    until: datetime | None,
) -> list[Any]:
    filters = []
    if action:
        filters.append(AuditLog.action.contains(action, autoescape=True))
    if actor_id:
        filters.append(AuditLog.actor_id == actor_id)
    if object_type:
        filters.append(AuditLog.object_type == object_type)
    if since is not None:
        filters.append(AuditLog.created_at >= _aware(since))
    if until is not None:
        filters.append(AuditLog.created_at <= _aware(until))
    return filters


async def _audit_rows(
    session: SessionDep, filters: list[Any], *, limit: int, offset: int
) -> tuple[int, list[AuditLog]]:
    total = (await session.execute(select(func.count(AuditLog.id)).where(*filters))).scalar_one()
    rows = (
        (
            await session.execute(
                select(AuditLog)
                .where(*filters)
                .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return int(total), list(rows)


def _audit_entry(row: AuditLog) -> AuditEntry:
    return AuditEntry(
        id=row.id,
        actor_id=row.actor_id,
        actor_type=row.actor_type,
        action=row.action,
        object_type=row.object_type,
        object_id=row.object_id,
        detail=_audit_detail(dict(row.detail or {})),
        created_at=row.created_at,
    )


def _csv_safe(value: str) -> str:
    # Spreadsheet formula injection: a leading =, +, - or @ is prefixed with a quote.
    return "'" + value if value[:1] in {"=", "+", "-", "@"} else value


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


@router.get("/backup", response_model=BackupStatus)
async def get_backup_status(principal: ConfigManage, session: SessionDep) -> BackupStatus:
    return await backup_status.latest_backup(session)


def _gate_policy_model(state: gate_policy.GatePolicy) -> GatePolicy:
    return GatePolicy(
        min_quality=state.min_quality,
        default_min_quality=state.default_min_quality,
        updated_at=state.updated_at,
        updated_by=state.updated_by,
    )


@router.get("/gate", response_model=GatePolicy)
async def get_gate_policy(principal: ConfigManage, session: SessionDep) -> GatePolicy:
    return _gate_policy_model(await gate_policy.read_gate_policy(session))


@router.put("/gate", response_model=GatePolicy)
async def set_gate_policy(
    body: GatePolicyRequest, principal: ConfigManage, session: SessionDep
) -> GatePolicy:
    state = await gate_policy.set_gate_min_quality(
        session,
        grade=body.min_quality,
        note=body.note,
        actor_id=principal.user_id,
    )
    return _gate_policy_model(state)


def _interpretation_policy_model(
    state: interpretation_policy.InterpretationPolicySetting,
) -> InterpretationPolicyState:
    return InterpretationPolicyState(
        policy=state.policy,
        default_policy=state.default_policy,
        updated_at=state.updated_at,
        updated_by=state.updated_by,
    )


@router.get("/interpretations", response_model=InterpretationPolicyState)
async def get_interpretation_policy(
    principal: ConfigManage, session: SessionDep
) -> InterpretationPolicyState:
    return _interpretation_policy_model(
        await interpretation_policy.read_interpretation_policy(session)
    )


@router.put("/interpretations", response_model=InterpretationPolicyState)
async def set_interpretation_policy_route(
    body: InterpretationPolicyRequest, principal: ConfigManage, session: SessionDep
) -> InterpretationPolicyState:
    state = await interpretation_policy.set_interpretation_policy(
        session,
        policy=body.policy,
        note=body.note,
        actor_id=principal.user_id,
    )
    return _interpretation_policy_model(state)


def _direct_index_model(state: direct_index.DirectIndexPolicy) -> DirectIndexPolicy:
    return DirectIndexPolicy(
        enabled=state.enabled,
        effective=state.effective,
        suspended_reason=state.suspended_reason,
        updated_at=state.updated_at,
        updated_by=state.updated_by,
    )


@router.get("/direct-index", response_model=DirectIndexPolicy)
async def get_direct_index(
    request: Request, principal: ConfigManage, session: SessionDep
) -> DirectIndexPolicy:
    return _direct_index_model(await direct_index.read_policy(session, request.app.state.settings))


@router.put("/direct-index", response_model=DirectIndexPolicy)
async def set_direct_index(
    body: DirectIndexPolicyRequest,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> DirectIndexPolicy:
    state = await direct_index.set_enabled(
        session,
        request.app.state.settings,
        enabled=body.enabled,
        note=body.note,
        actor_id=principal.user_id,
    )
    return _direct_index_model(state)


@router.get("/four-eyes", response_model=FourEyesStatus)
async def get_four_eyes(
    request: Request, principal: ConfigManage, session: SessionDep
) -> FourEyesStatus:
    status = await four_eyes.effective_four_eyes(session, request.app.state.settings)
    return FourEyesStatus(enabled=status.enabled, source=status.source)


@router.put("/four-eyes", response_model=FourEyesStatus)
async def set_four_eyes(
    body: FourEyesRequest,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> FourEyesStatus:
    status = await four_eyes.set_four_eyes(
        session,
        request.app.state.settings,
        enabled=body.enabled,
        actor_id=principal.user_id,
    )
    return FourEyesStatus(enabled=status.enabled, source=status.source)


@router.get("/publishers", response_model=PublisherListInfo)
async def list_publishers(
    request: Request, principal: ConfigManage, session: SessionDep
) -> PublisherListInfo:
    base = request.app.state.publisher_base
    overrides = await publisher_overrides.load_overrides(session)
    effective = publisher_overrides.effective_registry(base, overrides)
    by_key = {str(entry["key"]): entry for entry in overrides if entry.get("key")}
    entries = [
        PublisherEntryInfo(
            key=str(entry.get("key") or ""),
            publisher=entry.get("publisher"),
            grade=str(entry.get("grade", "D")),
            disputed=bool(entry.get("disputed")),
            overridden=str(entry.get("key")) in by_key,
        )
        for entry in effective.entries
        if entry.get("key")
    ]
    return PublisherListInfo(
        version=base.version,
        effective_version=effective.version,
        entries=entries,
        overrides=overrides,
    )


@router.put("/publishers/overrides", response_model=PublisherListInfo)
async def set_publisher_overrides(
    body: PublisherOverridesRequest,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> PublisherListInfo:
    base = request.app.state.publisher_base
    cleaned = await publisher_overrides.write_overrides(
        session, base, [entry.model_dump(exclude_none=True) for entry in body.entries]
    )
    request.app.state.publishers = publisher_overrides.effective_registry(base, cleaned)
    return await list_publishers(request, principal, session)


@router.get("/publishers/diff", response_model=list[PublisherDiffEntry])
async def publisher_diff(
    request: Request, principal: ConfigManage, session: SessionDep
) -> list[PublisherDiffEntry]:
    base = request.app.state.publisher_base
    changes = publisher_overrides.diff(base, await publisher_overrides.load_overrides(session))
    return [PublisherDiffEntry(**change) for change in changes]


@router.post("/publishers/resolve", response_model=PublisherResolveResponse)
async def resolve_publisher(
    body: PublisherResolveRequest,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> PublisherResolveResponse:
    base = request.app.state.publisher_base
    effective = publisher_overrides.effective_registry(
        base, await publisher_overrides.load_overrides(session)
    )
    match = effective.resolve(publisher=body.publisher, url=body.url, doi=body.doi)
    return PublisherResolveResponse(
        grade=match.grade, basis=match.basis, effective_version=effective.version
    )


@router.get("/publishers/impact", response_model=list[PublisherImpactEntry])
async def publisher_impact(
    request: Request, principal: ConfigManage, session: SessionDep
) -> list[PublisherImpactEntry]:
    base = request.app.state.publisher_base
    overrides = await publisher_overrides.load_overrides(session)
    affected = await publisher_overrides.affected_cache_entries(session, base, overrides)
    return [PublisherImpactEntry(**entry) for entry in affected]


def _persona_info(persona: Any, base: Any, overrides: dict[str, Any]) -> PersonaInfo:
    stored = overrides.get(persona.id) or {}
    return PersonaInfo(
        id=persona.id,
        name=persona.name,
        version=persona.version,
        enabled=persona.enabled,
        custom=base.get(persona.id) is None,
        overridden=persona.id in overrides,
        address_mode=persona.address_mode,
        tone=persona.tone,
        didactics=persona.didactics,
        moral_framing=persona.moral_framing,
        verdict_in_text=persona.verdict_in_text,
        substance_display=persona.substance_display,
        max_words=persona.max_words,
        rules=list(persona.rules),
        forbidden=list(persona.forbidden),
        checks=list(persona.checks),
        test_issues=[str(item) for item in stored.get("test_issues") or []],
    )


@router.get("/personas", response_model=list[PersonaInfo])
async def list_personas(
    request: Request, principal: ConfigManage, session: SessionDep
) -> list[PersonaInfo]:
    base = request.app.state.persona_base
    overrides = await persona_overrides.load_overrides(session)
    effective = persona_overrides.effective_registry(base, overrides)
    return [_persona_info(persona, base, overrides) for persona in effective.personas.values()]


@router.post("/personas/{persona_id}/preview", response_model=PersonaPreviewResponse)
async def preview_persona(
    persona_id: str,
    body: PersonaPreviewRequest,
    request: Request,
    principal: ConfigManage,
) -> PersonaPreviewResponse:
    settings = request.app.state.settings
    try:
        persona = request.app.state.personas.resolve(persona_id)
    except PersonaConfigError as exc:
        raise AppError(404, "unknown_persona", str(exc)) from exc
    language = body.language or settings.default_response_language
    if language not in settings.supported_languages:
        raise AppError(422, "unsupported_language", "The preview language is not supported.")
    outcome = await RenderingService(
        llm=LLMClient(settings, consumer="render", api_key_id=principal.api_key_id),
        personas=request.app.state.personas,
        moderation=ModerationService(
            LLMClient(
                settings,
                consumer="moderation",
                api_key_id=principal.api_key_id,
            )
        ),
        user_id=principal.user_id,
    ).render(sample_result(), persona_id=persona.id, language=language)
    rendering = outcome.rendering
    return PersonaPreviewResponse(
        persona_id=persona.id,
        persona_name=persona.name,
        persona_version=rendering.persona_version,
        language=rendering.language,
        sample_claim=SAMPLE_CLAIM,
        text=rendering.text,
        format=rendering.format,
        model_id=rendering.model_id,
        consistency=rendering.consistency,
        warnings=outcome.warnings,
    )


@router.put("/personas/{persona_id}", response_model=PersonaInfo)
async def write_persona(
    persona_id: str,
    body: PersonaWrite,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> PersonaInfo:
    base = request.app.state.persona_base
    fields = body.model_dump(exclude_none=True, exclude={"override_test"})
    await persona_overrides.write_persona(
        session,
        base,
        persona_id,
        fields,
        override_test=body.override_test,
        actor_id=principal.user_id,
    )
    overrides = await persona_overrides.load_overrides(session)
    request.app.state.personas = persona_overrides.effective_registry(base, overrides)
    return _persona_info(
        persona_overrides.build_persona(base, persona_id, overrides), base, overrides
    )


@router.delete("/personas/{persona_id}", status_code=204)
async def delete_persona(
    persona_id: str,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> None:
    base = request.app.state.persona_base
    await persona_overrides.delete_persona(session, base, persona_id)
    overrides = await persona_overrides.load_overrides(session)
    request.app.state.personas = persona_overrides.effective_registry(base, overrides)


@router.get("/methodology", response_model=MethodologySummary)
async def get_methodology(
    request: Request, principal: ConfigManage, session: SessionDep
) -> MethodologySummary:
    base = request.app.state.methodology_base
    overrides = await methodology_overrides.load_overrides(session)
    effective = methodology_overrides.effective_methodology(base, overrides)
    return MethodologySummary(
        patterns_version=effective.patterns_version,
        version=int(overrides.get("version", 0)),
        checklists=[
            {
                "topic": checklist.topic,
                "name": checklist.name,
                "version": checklist.version,
                "staleness_days": checklist.staleness_days,
                "confounders": [
                    {
                        "id": confounder.id,
                        "label": confounder.label,
                        "retrieval_hint": confounder.retrieval_hint,
                    }
                    for confounder in checklist.confounders
                ],
            }
            for checklist in effective.checklists.values()
        ],
        patterns=[{"id": pattern_id, **value} for pattern_id, value in effective.patterns.items()],
        overrides=overrides,
    )


@router.put("/methodology/patterns/{pattern_id}", response_model=MethodologySummary)
async def write_methodology_pattern(
    pattern_id: str,
    body: PatternOverrideRequest,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> MethodologySummary:
    base = request.app.state.methodology_base
    await methodology_overrides.write_pattern(
        session,
        base,
        pattern_id,
        body.model_dump(exclude_none=True),
        actor_id=principal.user_id,
    )
    request.app.state.methodology = await methodology_overrides.effective_methodology_for(
        session,
        request.app.state.settings.checklist_dir,
        request.app.state.settings.pattern_list_path,
    )
    return await get_methodology(request, principal, session)


@router.put("/methodology/checklists/{topic}", response_model=MethodologySummary)
async def write_methodology_checklist(
    topic: str,
    body: ChecklistOverrideRequest,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> MethodologySummary:
    base = request.app.state.methodology_base
    fields: dict[str, Any] = {}
    if body.staleness_days is not None:
        fields["staleness_days"] = body.staleness_days
    if body.confounders is not None:
        fields["confounders"] = [item.model_dump(exclude_none=True) for item in body.confounders]
    await methodology_overrides.write_checklist(
        session, base, topic, fields, actor_id=principal.user_id
    )
    request.app.state.methodology = await methodology_overrides.effective_methodology_for(
        session,
        request.app.state.settings.checklist_dir,
        request.app.state.settings.pattern_list_path,
    )
    return await get_methodology(request, principal, session)


@router.post("/reindex", status_code=202, response_model=ReindexAccepted)
async def start_reindex(
    body: ReindexRequest,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> ReindexAccepted:
    job, documents, model_id, changed = await reindex.create_reindex_job(
        session,
        request.app.state.settings,
        user_id=principal.user_id,
        reason=body.reason,
        confirm=body.confirm,
    )
    return ReindexAccepted(
        job_id=job.id, documents=documents, embedding_model_id=model_id, model_changed=changed
    )


@router.get("/reindex/{job_id}", response_model=ReindexStatus)
async def reindex_status(
    job_id: str, principal: ConfigManage, session: SessionDep
) -> ReindexStatus:
    job = await session.get(JobRow, job_id)
    if job is None or job.kind != "reindex":
        raise AppError(404, "not_found", "The re-index job does not exist.")
    return ReindexStatus(
        job_id=job.id,
        state=job.state,
        progress=job.progress,
        documents=len((job.payload or {}).get("document_ids") or []),
        error=job.error,
    )


@router.post("/moderation-test", response_model=ModerationTestResult)
async def moderation_test(
    body: ModerationTestRequest,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> ModerationTestResult:
    """Run the benign moderation probe the wizard uses, without changing setup state."""
    if not body.confirm:
        raise AppError(
            422,
            "confirmation_required",
            "The moderation test spends a model call and needs explicit confirmation.",
        )
    service = ModerationService(LLMClient(request.app.state.settings, consumer="setup"))
    result = await service.classify_check(SETUP_MODERATION_SAMPLE, user_id=None)
    return ModerationTestResult(
        backend=result.backend or "",
        flagged=result.flagged,
        categories=list(result.categories),
    )


@router.get("/ops", response_model=OpsStatus)
async def get_ops_status(principal: ConfigManage, session: SessionDep) -> OpsStatus:
    indexing = await indexing_status(session)
    budget = await instance_budget.get_instance_budget(session)
    threshold = max(1.0, budget.monthly_budget_usd * 0.1)
    return OpsStatus(
        active_indexing=len(indexing.active),
        aborted_indexing=len(indexing.aborted),
        budget_remaining_usd=budget.remaining_usd,
        budget_low=budget.remaining_usd <= threshold,
    )


@router.get("/instance-budget", response_model=InstanceBudgetStatus)
async def get_instance_budget(principal: ConfigManage, session: SessionDep) -> InstanceBudgetStatus:
    try:
        status = await instance_budget.get_instance_budget(session)
    except instance_budget.InstanceBudgetError as exc:
        raise AppError(503, "setup_required", str(exc)) from exc
    return InstanceBudgetStatus(**status.__dict__)


@router.put("/instance-budget", response_model=InstanceBudgetStatus)
async def set_instance_budget(
    body: InstanceBudgetRequest,
    principal: ConfigManage,
    session: SessionDep,
) -> InstanceBudgetStatus:
    try:
        status = await instance_budget.set_instance_budget(
            session,
            monthly_budget_usd=body.monthly_budget_usd,
            actor_id=principal.user_id,
        )
    except instance_budget.InstanceBudgetError as exc:
        raise AppError(503, "setup_required", str(exc)) from exc
    return InstanceBudgetStatus(**status.__dict__)


@router.get("/budgets", response_model=RoleBudgets)
async def get_budgets(principal: ConfigManage, session: SessionDep) -> RoleBudgets:
    return RoleBudgets(roles=await registry.get_role_budgets(session))


@router.put("/budgets", response_model=RoleBudgets)
async def set_budgets(
    body: RoleBudgets, principal: ConfigManage, session: SessionDep
) -> RoleBudgets:
    return RoleBudgets(
        roles=await registry.set_role_budgets(session, body.roles, actor_id=principal.user_id)
    )


@router.get("/retention", response_model=RetentionStatus)
async def get_retention(
    request: Request, principal: ConfigManage, session: SessionDep
) -> RetentionStatus:
    status = await retention.retention_status(session, request.app.state.settings)
    return RetentionStatus(**status.as_dict())


@router.post("/retention/run", response_model=RetentionRunResult)
async def run_retention_now(
    body: RetentionRunRequest,
    request: Request,
    principal: ConfigManage,
    session: SessionDep,
) -> RetentionRunResult:
    report = await retention.run_retention(
        session,
        request.app.state.settings,
        dry_run=body.dry_run,
        actor_id=principal.user_id,
        actor_type="user",
    )
    return RetentionRunResult(**report.as_dict())
