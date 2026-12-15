"""Reviewed bulk editorial actions over a frozen selection (PROTOCOL §8.8).

A preview resolves either the loaded page's ids or the queue filter and stores the
documents it could change. Confirmation starts that stored set, not a fresh query: a
document that starts matching later must not join a set the editor already reviewed, and
a document that stops being eligible is skipped at its turn. Small actions finish in the
request; larger ones continue in committed chunks so the UI can reload and a retry
cannot apply a change twice.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import (
    BulkActionPreviewRequest,
    BulkActionSetting,
    BulkActionView,
    BulkDeleteSetting,
    BulkQualitySetting,
    BulkRedistributionSetting,
    ReviewQueueFilters,
)
from app.core.errors import AppError
from app.core.ids import new_id, utcnow
from app.db.models import (
    AuditLog,
    Document,
    DocumentBulkAction,
    DocumentBulkActionItem,
    Instance,
    User,
)
from app.db.models import (
    Job as JobRow,
)
from app.services.auth import effective_permissions
from app.services.documents import (
    apply_source_quality,
    cancel_queued_index_jobs_for_documents,
    review_queue_statement,
    update_corpus_version,
)
from app.services.federation.changes import record_document_change

PREVIEW_TTL = timedelta(minutes=15)
# The loaded page is at most 200 rows. Larger selections (a filter can match thousands)
# continue in the worker; the same size is the commit chunk, so one chunk is one page.
SYNC_LIMIT = 200
CHUNK_SIZE = 200
_QUALITY_STATES = frozenset({"approved", "indexing", "indexed"})
_STATUSES_ACTIVE = ("queued", "running", "paused", "failed")
_REDISTRIBUTION_RANK = {"metadata_only": 0, "excerpts_only": 1, "full_text": 2}
_BULK_JOB_KIND = "document_bulk_action"


@dataclass(slots=True)
class _Candidate:
    """The few fields preview needs; loading whole documents for thousands is wasteful."""

    id: str
    state: str
    source_quality: str
    redistribution: str
    via_instance_id: str | None
    deleted: bool = False


def _stored_setting(config: dict[str, Any]) -> BulkActionSetting:
    """Validate a stored setting through its discriminator without a generic adapter."""
    kind = config.get("kind")
    if kind == "delete":
        return BulkDeleteSetting.model_validate(config)
    if kind == "quality":
        return BulkQualitySetting.model_validate(config)
    if kind == "redistribution":
        return BulkRedistributionSetting.model_validate(config)
    raise ValueError(f"Unknown stored bulk action kind: {kind!r}")


def _skip_reason(setting: BulkActionSetting, document: _Candidate) -> str | None:
    """Why this document cannot receive the setting right now, or ``None`` if it can."""
    if setting.kind == "delete":
        return (
            "invalid_state"
            if document.deleted
            or document.state in {"approved", "indexing", "indexed", "withdrawn"}
            else None
        )
    if document.state not in _QUALITY_STATES:
        return "invalid_state"
    if setting.kind == "quality":
        return "unchanged" if document.source_quality == setting.source_quality else None
    if document.redistribution == setting.redistribution:
        return "unchanged"
    if (
        document.via_instance_id is not None
        and _REDISTRIBUTION_RANK[setting.redistribution]
        > _REDISTRIBUTION_RANK[document.redistribution]
    ):
        return "imported_narrowing"
    return None


def _candidate(document: Document) -> _Candidate:
    return _Candidate(
        id=document.id,
        state=document.state,
        source_quality=document.source_quality,
        redistribution=document.redistribution,
        via_instance_id=document.via_instance_id,
        deleted=document.deleted,
    )


def _add_reason(reasons: dict[str, int], code: str) -> None:
    reasons[code] = reasons.get(code, 0) + 1


async def _resolve_candidates(
    session: AsyncSession, selector: Any
) -> tuple[list[_Candidate], int, dict[str, int]]:
    """Resolve one scope to candidates, preserving a deterministic order."""
    if selector.filters is not None:
        statement = review_queue_statement(selector.filters).with_only_columns(
            Document.id,
            Document.state,
            Document.source_quality,
            Document.redistribution,
            Document.via_instance_id,
        )
        rows = (await session.execute(statement.order_by(Document.created_at, Document.id))).all()
        candidates = [
            _Candidate(
                id=row.id,
                state=row.state,
                source_quality=row.source_quality,
                redistribution=row.redistribution,
                via_instance_id=row.via_instance_id,
            )
            for row in rows
        ]
        return candidates, len(candidates), {}

    unique_ids = list(dict.fromkeys(selector.document_ids or []))
    rows = (
        await session.execute(
            select(
                Document.id,
                Document.state,
                Document.source_quality,
                Document.redistribution,
                Document.via_instance_id,
            ).where(Document.id.in_(unique_ids), Document.deleted.is_(False))
        )
    ).all()
    by_id = {row.id: row for row in rows}
    candidates = [
        _Candidate(
            id=row.id,
            state=row.state,
            source_quality=row.source_quality,
            redistribution=row.redistribution,
            via_instance_id=row.via_instance_id,
        )
        for row in rows
    ]
    missing = len(unique_ids) - len(by_id)
    return candidates, len(unique_ids), {"not_found": missing} if missing else {}


def _view(action: DocumentBulkAction) -> BulkActionView:
    filters = None
    if action.selector_kind == "matching":
        raw = (action.selector or {}).get("filters")
        if raw is not None:
            filters = ReviewQueueFilters.model_validate(raw)
    mode = "immediate" if int(action.eligible or 0) <= SYNC_LIMIT else "background"
    return BulkActionView(
        id=action.id,
        action=_stored_setting(action.config),
        status=action.status,
        mode=mode,
        matched=action.matched,
        eligible=action.eligible,
        changed=action.changed,
        skipped=action.skipped,
        failed=action.failed,
        skipped_reasons=dict(action.skipped_reasons or {}),
        filters=filters,
        error=action.error,
        expires_at=action.preview_expires_at,
        created_at=action.created_at,
        updated_at=action.updated_at,
        started_at=action.started_at,
        finished_at=action.finished_at,
    )


async def preview_bulk_action(
    session: AsyncSession,
    *,
    actor_id: str,
    list_version: str,
    request: BulkActionPreviewRequest,
) -> BulkActionView:
    """Resolve and freeze the selection, without changing any document."""
    setting = request.action
    candidates, matched, initial_reasons = await _resolve_candidates(session, request.selector)
    eligible_ids: list[str] = []
    reasons = dict(initial_reasons)
    for candidate in candidates:
        code = _skip_reason(setting, candidate)
        if code is None:
            eligible_ids.append(candidate.id)
        else:
            _add_reason(reasons, code)
    now = utcnow()
    # Previews are cheap to recreate and expensive to keep forever. Drop abandoned ones
    # after a grace period well beyond their 15-minute start window.
    await session.execute(
        delete(DocumentBulkAction).where(
            DocumentBulkAction.status.in_(("preview", "expired")),
            DocumentBulkAction.preview_expires_at < now - timedelta(hours=1),
        )
    )
    action = DocumentBulkAction(
        id=new_id("bka"),
        actor_id=actor_id,
        action=setting.kind,
        config=setting.model_dump(mode="json"),
        list_version=list_version,
        selector_kind="matching" if request.selector.filters is not None else "visible",
        selector=(
            {"filters": request.selector.filters.model_dump(mode="json", exclude_none=True)}
            if request.selector.filters is not None
            else {"document_ids": list(dict.fromkeys(request.selector.document_ids or []))}
        ),
        status="preview",
        matched=matched,
        eligible=len(eligible_ids),
        changed=0,
        skipped=matched - len(eligible_ids),
        failed=0,
        skipped_reasons=reasons,
        preview_expires_at=now + PREVIEW_TTL,
        created_at=now,
        updated_at=now,
    )
    session.add(action)
    session.add_all(
        DocumentBulkActionItem(
            action_id=action.id,
            document_id=document_id,
            position=position,
            status="pending",
        )
        for position, document_id in enumerate(eligible_ids)
    )
    await session.commit()
    return _view(action)


async def _action_for_actor(
    session: AsyncSession, action_id: str, actor_id: str, *, lock: bool = False
) -> DocumentBulkAction:
    statement = select(DocumentBulkAction).where(DocumentBulkAction.id == action_id)
    if lock:
        statement = statement.with_for_update()
    action = (await session.execute(statement)).scalar_one_or_none()
    if action is None or action.actor_id != actor_id:
        raise AppError(404, "not_found", "The bulk action does not exist.")
    return action


async def get_bulk_action(
    session: AsyncSession, *, action_id: str, actor_id: str
) -> BulkActionView:
    return _view(await _action_for_actor(session, action_id, actor_id))


async def list_bulk_actions(
    session: AsyncSession, *, actor_id: str, limit: int = 10
) -> list[BulkActionView]:
    """The caller's unfinished or failed actions, so a reload can resume the status strip."""
    rows = (
        (
            await session.execute(
                select(DocumentBulkAction)
                .where(
                    DocumentBulkAction.actor_id == actor_id,
                    DocumentBulkAction.status.in_(_STATUSES_ACTIVE),
                    DocumentBulkAction.dismissed_at.is_(None),
                )
                .order_by(DocumentBulkAction.created_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [_view(action) for action in rows]


def _queue_action_job(session: AsyncSession, action: DocumentBulkAction, *, now: datetime) -> None:
    session.add(
        JobRow(
            id=new_id("job"),
            kind=_BULK_JOB_KIND,
            state="queued",
            payload={"action_id": action.id},
            progress=0.0,
            user_id=action.actor_id,
            created_at=now,
        )
    )


async def start_bulk_action(
    session: AsyncSession, *, action_id: str, actor_id: str
) -> BulkActionView:
    """Start the frozen selection once in the request, or queue it beyond the page size."""
    action = await _action_for_actor(session, action_id, actor_id, lock=True)
    now = utcnow()
    if action.status == "preview" and action.preview_expires_at <= now:
        action.status = "expired"
        action.updated_at = now
        await session.commit()
        raise AppError(
            410,
            "preview_expired",
            "The reviewed selection expired. Preview the selection again.",
        )
    if action.status != "preview":
        raise AppError(
            409,
            "already_started",
            "This selection was already started or is no longer a preview.",
        )
    if action.eligible == 0:
        raise AppError(409, "no_eligible_documents", "No document can receive this change.")

    if action.eligible <= SYNC_LIMIT:
        action.status = "running"
        action.started_at = now
        action.updated_at = now
        try:
            await _process_pending(
                session, action, actor_id=actor_id, limit=None, commit_chunk=False
            )
            await _finalize_action(session, action)
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        return _view(action)

    action.status = "queued"
    action.updated_at = now
    _queue_action_job(session, action, now=now)
    await session.commit()
    return _view(action)


async def retry_bulk_action(
    session: AsyncSession, *, action_id: str, actor_id: str
) -> BulkActionView:
    action = await _action_for_actor(session, action_id, actor_id, lock=True)
    if action.status not in {"failed", "paused"}:
        raise AppError(409, "invalid_state", "Only a failed or paused batch action can be retried.")
    now = utcnow()
    action.status = "queued"
    action.error = None
    action.dismissed_at = None
    action.updated_at = now
    action.finished_at = None
    _queue_action_job(session, action, now=now)
    await session.commit()
    return _view(action)


async def dismiss_bulk_action(
    session: AsyncSession, *, action_id: str, actor_id: str
) -> BulkActionView:
    action = await _action_for_actor(session, action_id, actor_id, lock=True)
    if action.status not in {"failed", "paused"}:
        raise AppError(
            409, "invalid_state", "Only a failed or paused batch action can be dismissed."
        )
    action.dismissed_at = utcnow()
    action.updated_at = utcnow()
    await session.commit()
    return _view(action)


async def _actor_may_review(session: AsyncSession, actor_id: str) -> bool:
    user = await session.get(User, actor_id)
    return bool(
        user is not None and user.is_active and "documents:review" in effective_permissions(user)
    )


def _set_reason_counts(action: DocumentBulkAction, reasons: dict[str, int]) -> None:
    action.skipped_reasons = dict(reasons)


async def _process_pending(
    session: AsyncSession,
    action: DocumentBulkAction,
    *,
    actor_id: str,
    limit: int | None,
    commit_chunk: bool,
) -> int:
    """Apply pending items once, re-checking each document's current eligibility."""
    statement = (
        select(DocumentBulkActionItem)
        .where(
            DocumentBulkActionItem.action_id == action.id,
            DocumentBulkActionItem.status == "pending",
        )
        .order_by(DocumentBulkActionItem.position)
    )
    if limit is not None:
        statement = statement.limit(limit)
    items = list((await session.execute(statement)).scalars().all())
    if not items:
        return 0
    setting = _stored_setting(action.config)
    ids = [item.document_id for item in items]
    # One deterministic lock order across actions prevents opposite-order deadlocks.
    documents = {
        document.id: document
        for document in (
            (
                await session.execute(
                    select(Document)
                    .where(Document.id.in_(ids), Document.deleted.is_(False))
                    .order_by(Document.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
    }
    now = utcnow()
    decisions: list[tuple[DocumentBulkActionItem, Document | None, str | None]] = []
    for item in items:
        document = documents.get(item.document_id)
        code = "not_found" if document is None else _skip_reason(setting, _candidate(document))
        decisions.append((item, document, code))
    delete_ids = [
        document.id
        for _, document, code in decisions
        if setting.kind == "delete" and code is None and document is not None
    ]
    cancelled = await cancel_queued_index_jobs_for_documents(
        session, delete_ids, reason="document_deleted"
    )

    reasons = dict(action.skipped_reasons or {})
    changed = 0
    skipped = 0
    for item, document, code in decisions:
        if code is not None or document is None:
            item.status = "skipped"
            item.code = code or "not_found"
            item.processed_at = now
            item.before_value = None
            item.after_value = None
            _add_reason(reasons, item.code)
            skipped += 1
            continue
        if setting.kind == "delete":
            previous_state = document.state
            document.deleted = True
            document.updated_at = now
            if document.approved_at is not None:
                await record_document_change(
                    session, document=document, deleted=True, changed_at=now
                )
            item.before_value = {"state": previous_state}
            item.after_value = {"deleted": True}
            await _audit(
                session,
                actor_id=actor_id,
                action="document_deleted",
                document_id=document.id,
                detail={
                    "state": previous_state,
                    "duplicate_of": document.duplicate_of,
                    "batch_id": document.batch_id,
                    "cancelled_index_jobs": cancelled.get(document.id, 0),
                    "batch": True,
                    "bulk_action_id": action.id,
                },
                now=now,
            )
        elif setting.kind == "quality":
            previous = apply_source_quality(
                document,
                setting.source_quality,
                actor_id=actor_id,
                list_version=action.list_version,
            )
            item.before_value = {"source_quality": previous}
            item.after_value = {"source_quality": setting.source_quality}
            await _audit(
                session,
                actor_id=actor_id,
                action="document_quality_changed",
                document_id=document.id,
                detail={
                    "source_quality": setting.source_quality,
                    "previous_source_quality": previous,
                    "note": setting.note,
                    "batch": True,
                    "bulk_action_id": action.id,
                },
                now=now,
            )
        else:
            previous = document.redistribution
            document.redistribution = setting.redistribution
            document.updated_at = now
            await record_document_change(session, document=document, changed_at=now)
            item.before_value = {"redistribution": previous}
            item.after_value = {"redistribution": setting.redistribution}
            await _audit(
                session,
                actor_id=actor_id,
                action="document_redistribution_changed",
                document_id=document.id,
                detail={
                    "redistribution": setting.redistribution,
                    "previous_redistribution": previous,
                    "reason": setting.reason,
                    "batch": True,
                    "bulk_action_id": action.id,
                },
                now=now,
            )
        item.status = "changed"
        item.code = None
        item.processed_at = now
        changed += 1

    action.changed += changed
    action.skipped += skipped
    action.updated_at = now
    _set_reason_counts(action, reasons)
    if commit_chunk:
        await session.commit()
    return len(items)


async def _audit(
    session: AsyncSession,
    *,
    actor_id: str,
    action: str,
    document_id: str,
    detail: dict[str, Any],
    now: datetime,
) -> None:
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user",
            action=action,
            object_type="document",
            object_id=document_id,
            detail=detail,
            created_at=now,
        )
    )


async def _finalize_action(session: AsyncSession, action: DocumentBulkAction) -> None:
    """Close an action once every item is done and write its single summary audit."""
    # Sessions here disable autoflush; the immediate path has not committed its item
    # updates yet and would otherwise still count them as pending.
    await session.flush()
    pending = int(
        (
            await session.execute(
                select(func.count())
                .select_from(DocumentBulkActionItem)
                .where(
                    DocumentBulkActionItem.action_id == action.id,
                    DocumentBulkActionItem.status == "pending",
                )
            )
        ).scalar_one()
    )
    if pending:
        return
    now = utcnow()
    action.status = "completed"
    action.error = None
    action.finished_at = now
    action.updated_at = now
    if action.action == "quality" and action.changed:
        instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
        if instance is not None:
            await update_corpus_version(session, instance)
    if action.selector_kind != "matching":
        return
    selector = action.selector or {}
    filters = selector.get("filters")
    action_name = {
        "delete": "document_bulk_deleted",
        "quality": "document_quality_bulk_changed",
        "redistribution": "document_redistribution_bulk_changed",
    }[action.action]
    detail: dict[str, Any] = {
        "matched": action.matched,
        "eligible": action.eligible,
        "changed": action.changed,
        "skipped": action.skipped,
        "skipped_reasons": dict(action.skipped_reasons or {}),
        "filters": filters,
        "bulk_action_id": action.id,
    }
    if action.action == "quality":
        detail["source_quality"] = (action.config or {}).get("source_quality")
        detail["note"] = (action.config or {}).get("note")
    elif action.action == "redistribution":
        detail["redistribution"] = (action.config or {}).get("redistribution")
        detail["reason"] = (action.config or {}).get("reason")
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=action.actor_id,
            actor_type="user",
            action=action_name,
            object_type="document_selection",
            object_id=None,
            detail=detail,
            created_at=now,
        )
    )


async def run_bulk_action_job(session: AsyncSession, job: JobRow) -> None:
    """Worker entry point: finish pending items in durable chunks."""
    action_id = str((job.payload or {}).get("action_id") or "")
    action = await session.get(DocumentBulkAction, action_id)
    if action is None:
        return
    if action.status == "completed":
        return
    now = utcnow()
    action.status = "running"
    action.error = None
    action.started_at = action.started_at or now
    action.updated_at = now
    await session.commit()
    try:
        while True:
            if not await _actor_may_review(session, action.actor_id):
                action.status = "paused"
                action.error = {
                    "code": "permission_revoked",
                    "message": "The reviewing account no longer has editorial permission.",
                }
                action.updated_at = utcnow()
                await session.commit()
                return
            processed = await _process_pending(
                session,
                action,
                actor_id=action.actor_id,
                limit=CHUNK_SIZE,
                commit_chunk=True,
            )
            if processed == 0:
                break
        await _finalize_action(session, action)
        await session.commit()
    except Exception as exc:
        await session.rollback()
        # The job runner retries transport-like failures. Keep the row honest so the UI
        # shows a queued retry instead of an eternal "running". On the last attempt leave
        # a retryable failure the editor can start again.
        failed_action = await session.get(DocumentBulkAction, action_id)
        if failed_action is not None:
            failed_action.status = "failed" if int(job.attempts or 0) >= 3 else "queued"
            failed_action.error = {
                "code": "bulk_action_failed",
                "message": type(exc).__name__,
            }
            failed_action.updated_at = utcnow()
            await session.commit()
        raise
