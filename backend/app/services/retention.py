"""Retention jobs for context metadata, job events and terminal jobs.

Context text is redacted from old results while the result row and its verdict stay. A
terminal job older than the job retention period loses its payload (input text, URL,
context) while the row keeps its state, result id and counts; terminal job rows without a
result are deleted. Usage events older than the
configured period are aggregated into monthly rollups (bucketed by user, consumer,
provider and model), then the detail events are purged; the aggregate keeps costs and
counts, never contents. Every run writes an audit row with counts, including a dry run.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, Job, JobEvent, Result, UsageEvent, UsageRollup

logger = logging.getLogger(__name__)


@dataclass
class RetentionReport:
    contexts_redacted: int = 0
    job_events_deleted: int = 0
    jobs_deleted: int = 0
    job_payloads_redacted: int = 0
    usage_events_rolled_up: int = 0
    usage_events_deleted: int = 0
    audit_entries_deleted: int = 0
    dry_run: bool = False

    def as_dict(self) -> dict[str, int | bool]:
        return {
            "contexts_redacted": self.contexts_redacted,
            "job_events_deleted": self.job_events_deleted,
            "jobs_deleted": self.jobs_deleted,
            "job_payloads_redacted": self.job_payloads_redacted,
            "usage_events_rolled_up": self.usage_events_rolled_up,
            "usage_events_deleted": self.usage_events_deleted,
            "audit_entries_deleted": self.audit_entries_deleted,
            "dry_run": self.dry_run,
        }


@dataclass
class RetentionStatus:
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

    def as_dict(self) -> dict[str, Any]:
        return {
            "context_retention_days": self.context_retention_days,
            "job_event_retention_days": self.job_event_retention_days,
            "job_retention_days": self.job_retention_days,
            "usage_event_retention_days": self.usage_event_retention_days,
            "audit_retention_days": self.audit_retention_days,
            "contexts_due": self.contexts_due,
            "job_events_due": self.job_events_due,
            "jobs_due": self.jobs_due,
            "job_payloads_due": self.job_payloads_due,
            "usage_events_due": self.usage_events_due,
            "audit_entries_due": self.audit_entries_due,
            "last_run_at": self.last_run_at,
            "last_run": self.last_run,
        }


def _redactable_payload_clauses(cutoff: datetime) -> tuple[Any, ...]:
    """Old terminal jobs that keep their row because a result references them.

    A job without a result is deleted by the job retention rule, so redacting its payload
    would be counted twice; only surviving rows lose their payload (finding M1).
    """
    return (
        Job.created_at < cutoff,
        Job.state.in_(["done", "failed", "cancelled"]),
        exists().where(Result.job_id == Job.id),
        Job.payload != func.jsonb_build_object(),
    )


async def retention_status(session: AsyncSession, settings: Settings) -> RetentionStatus:
    """Count what the next run would touch; do not mutate anything."""
    now = utcnow()
    context_cutoff = now - timedelta(days=settings.context_retention_days)
    event_cutoff = now - timedelta(days=settings.job_event_retention_days)
    job_cutoff = now - timedelta(days=settings.job_retention_days)
    usage_cutoff = now - timedelta(days=settings.usage_event_retention_days)
    audit_cutoff = now - timedelta(days=settings.audit_retention_days)
    contexts_due = (
        await session.execute(
            select(func.count(Result.id)).where(
                Result.created_at < context_cutoff,
                Result.deleted.is_(False),
                or_(
                    Result.input["context"].isnot(None),
                    Result.input["url"].isnot(None),
                    Result.input["file_name"].isnot(None),
                ),
            )
        )
    ).scalar_one()
    job_events_due = (
        await session.execute(
            select(func.count(JobEvent.id)).where(JobEvent.created_at < event_cutoff)
        )
    ).scalar_one()
    jobs_due = (
        await session.execute(
            select(func.count(Job.id)).where(
                Job.created_at < job_cutoff,
                Job.state.in_(["done", "failed", "cancelled"]),
                ~exists().where(Result.job_id == Job.id),
            )
        )
    ).scalar_one()
    job_payloads_due = (
        await session.execute(
            select(func.count(Job.id)).where(
                *_redactable_payload_clauses(job_cutoff),
            )
        )
    ).scalar_one()
    usage_events_due = (
        await session.execute(
            select(func.count(UsageEvent.id)).where(UsageEvent.created_at < usage_cutoff)
        )
    ).scalar_one()
    audit_entries_due = (
        await session.execute(
            select(func.count(AuditLog.id)).where(AuditLog.created_at < audit_cutoff)
        )
    ).scalar_one()
    last = (
        await session.execute(
            select(AuditLog)
            .where(AuditLog.action == "retention_run")
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return RetentionStatus(
        context_retention_days=settings.context_retention_days,
        job_event_retention_days=settings.job_event_retention_days,
        job_retention_days=settings.job_retention_days,
        usage_event_retention_days=settings.usage_event_retention_days,
        audit_retention_days=settings.audit_retention_days,
        contexts_due=int(contexts_due),
        job_events_due=int(job_events_due),
        jobs_due=int(jobs_due),
        job_payloads_due=int(job_payloads_due),
        usage_events_due=int(usage_events_due),
        audit_entries_due=int(audit_entries_due),
        last_run_at=last.created_at if last else None,
        last_run=dict(last.detail) if last else None,
    )


async def run_retention(
    session: AsyncSession,
    settings: Settings,
    *,
    dry_run: bool = False,
    actor_id: str | None = None,
    actor_type: str = "system",
) -> RetentionReport:
    now = utcnow()
    context_cutoff = now - timedelta(days=settings.context_retention_days)
    event_cutoff = now - timedelta(days=settings.job_event_retention_days)
    job_cutoff = now - timedelta(days=settings.job_retention_days)
    audit_cutoff = now - timedelta(days=settings.audit_retention_days)
    report = RetentionReport(dry_run=dry_run)

    rows = (
        (
            await session.execute(
                select(Result).where(
                    Result.created_at < context_cutoff,
                    Result.deleted.is_(False),
                    or_(
                        Result.input["context"].isnot(None),
                        Result.input["url"].isnot(None),
                        Result.input["file_name"].isnot(None),
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        payload = dict(row.input or {})
        if (
            payload.get("context") is None
            and payload.get("url") is None
            and payload.get("file_name") is None
        ):
            continue
        report.contexts_redacted += 1
        if dry_run:
            continue
        # PROTOCOL §15: author, URL, platform and post id are context metadata with the
        # same 90-day period. The old job cleared only `context`, so a post URL and an
        # uploaded file name stayed forever (finding M1).
        payload["context"] = None
        payload["url"] = None
        payload["file_name"] = None
        payload["context_redacted"] = True
        row.input = payload
    if rows and not dry_run:
        await session.flush()

    event_query = select(JobEvent.id).where(JobEvent.created_at < event_cutoff)
    if dry_run:
        report.job_events_deleted = len((await session.execute(event_query)).scalars().all())
    else:
        event_result = cast(
            CursorResult[Any],
            await session.execute(delete(JobEvent).where(JobEvent.created_at < event_cutoff)),
        )
        report.job_events_deleted = int(event_result.rowcount or 0)

    job_query = select(Job.id).where(
        Job.created_at < job_cutoff,
        Job.state.in_(["done", "failed", "cancelled"]),
        ~exists().where(Result.job_id == Job.id),
    )
    usage_cutoff = now - timedelta(days=settings.usage_event_retention_days)
    await _rollup_usage(session, usage_cutoff, report, dry_run=dry_run)

    job_ids = (await session.execute(job_query)).scalars().all()
    report.jobs_deleted = len(job_ids)
    payload_query = select(Job.id).where(*_redactable_payload_clauses(job_cutoff))
    payload_ids = (await session.execute(payload_query)).scalars().all()
    report.job_payloads_redacted = len(payload_ids)
    if not dry_run:
        if job_ids:
            await session.execute(delete(Job).where(Job.id.in_(job_ids)))
        if payload_ids:
            # Keep the row, its state, result id and attempts; only the input text, URL
            # and context in the payload are context metadata with the job retention
            # period (finding M1).
            await session.execute(update(Job).where(Job.id.in_(payload_ids)).values(payload={}))

    audit_query = select(AuditLog.id).where(AuditLog.created_at < audit_cutoff)
    if dry_run:
        report.audit_entries_deleted = len((await session.execute(audit_query)).scalars().all())
    else:
        audit_result = cast(
            CursorResult[Any],
            await session.execute(delete(AuditLog).where(AuditLog.created_at < audit_cutoff)),
        )
        report.audit_entries_deleted = int(audit_result.rowcount or 0)

    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type=actor_type,
            action="retention_run",
            object_type="retention",
            object_id=None,
            detail=report.as_dict(),
            created_at=now,
        )
    )
    # A dry run commits only its audit row: it never assigned redacted payloads above.
    await session.commit()
    logger.info("retention_run %s", report.as_dict())
    return report


async def _rollup_usage(
    session: AsyncSession,
    cutoff: Any,
    report: RetentionReport,
    *,
    dry_run: bool,
) -> None:
    month = func.date_trunc("month", UsageEvent.created_at).label("month")
    rows = (
        await session.execute(
            select(
                month,
                UsageEvent.user_id,
                UsageEvent.consumer,
                UsageEvent.provider,
                UsageEvent.model,
                func.count(UsageEvent.id),
                func.coalesce(func.sum(UsageEvent.tokens_in), 0),
                func.coalesce(func.sum(UsageEvent.tokens_out), 0),
                func.coalesce(func.sum(UsageEvent.cost_usd), 0),
            )
            .where(UsageEvent.created_at < cutoff)
            .group_by(
                month,
                UsageEvent.user_id,
                UsageEvent.consumer,
                UsageEvent.provider,
                UsageEvent.model,
            )
        )
    ).all()
    report.usage_events_rolled_up = sum(int(row[5]) for row in rows)
    if dry_run:
        return
    for row in rows:
        month_value = row[0].date() if hasattr(row[0], "date") else row[0]
        user_key = str(row[1] or "")
        existing = (
            await session.execute(
                select(UsageRollup).where(
                    UsageRollup.month == month_value,
                    UsageRollup.user_id == user_key,
                    UsageRollup.consumer == row[2],
                    UsageRollup.provider == row[3],
                    UsageRollup.model == row[4],
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                UsageRollup(
                    id=new_id("url"),
                    month=month_value,
                    user_id=user_key,
                    consumer=str(row[2]),
                    provider=str(row[3]),
                    model=str(row[4]),
                    events=int(row[5]),
                    tokens_in=int(row[6]),
                    tokens_out=int(row[7]),
                    cost_usd=Decimal(row[8]),
                    created_at=utcnow(),
                )
            )
        else:
            existing.events += int(row[5])
            existing.tokens_in += int(row[6])
            existing.tokens_out += int(row[7])
            existing.cost_usd = Decimal(existing.cost_usd) + Decimal(row[8])
    result = cast(
        CursorResult[Any],
        await session.execute(delete(UsageEvent).where(UsageEvent.created_at < cutoff)),
    )
    report.usage_events_deleted = int(result.rowcount or 0)
