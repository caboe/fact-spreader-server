"""Retention redacts old context and deletes old job events (IMPLEMENT Phase 5)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, Job, JobEvent, Result, UsageEvent, UsageRollup
from app.services.retention import run_retention
from sqlalchemy import select

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_retention_redacts_old_context_and_deletes_old_job_events(
    app: Any, settings: Any
) -> None:
    old = utcnow() - timedelta(days=200)
    async with app.state.db.session_factory() as session:
        result_row_id = new_id("fc")
        job = Job(
            id=new_id("job"),
            kind="check",
            state="done",
            payload={"text": "A retained claim.", "source_url": "https://social.example/post/1"},
            progress=1.0,
            created_at=old,
            started_at=old,
            finished_at=old,
            result_id=result_row_id,
        )
        no_result_job = Job(
            id=new_id("job"),
            kind="check",
            state="done",
            payload={"text": "An orphaned job payload."},
            progress=1.0,
            created_at=old,
            started_at=old,
            finished_at=old,
        )
        session.add_all([job, no_result_job])
        await session.flush()
        session.add(
            Result(
                id=result_row_id,
                job_id=job.id,
                version=1,
                status="complete",
                preliminary=False,
                turn_type="new_claim",
                input={
                    "type": "text",
                    "text": "A retained claim.",
                    "context": {"messages": [{"role": "user", "content": "private"}]},
                },
                detected_language="en",
                response_language="en",
                overall_verdict="true",
                statements=[],
                evidence=[],
                contradictions=[],
                argument_issues=[],
                clarification_questions=[],
                warnings=[],
                moderation={},
                pipeline={},
                created_at=old,
                completed_at=old,
                deleted=False,
            )
        )
        session.add(
            JobEvent(
                id=new_id("evt"),
                job_id=no_result_job.id,
                seq=1,
                event_type="state",
                data={},
                created_at=old,
            )
        )
        old_audit = AuditLog(
            id=new_id("aud"),
            actor_id=None,
            actor_type="system",
            action="user_created",
            object_type="user",
            object_id="usr_old",
            detail={},
            created_at=utcnow() - timedelta(days=400),
        )
        session.add(old_audit)
        await session.commit()
        old_job_id = no_result_job.id
        surviving_job_id = job.id
        old_audit_id = old_audit.id
        job_event_id = (
            await session.execute(select(JobEvent.id).where(JobEvent.job_id == no_result_job.id))
        ).scalar_one()
        result_id = (
            await session.execute(select(Result.id).where(Result.created_at == old))
        ).scalar_one()
    recent = utcnow() - timedelta(days=2)
    async with app.state.db.session_factory() as session:
        for _ in range(2):
            session.add(
                UsageEvent(
                    id=new_id("use"),
                    request_id=None,
                    user_id=None,
                    api_key_id=None,
                    consumer="pipeline",
                    role="verify",
                    provider="deepseek",
                    model="deepseek-chat",
                    tokens_in=100,
                    tokens_out=10,
                    cost_usd=0.001,
                    cost_estimated=False,
                    latency_ms=10,
                    status=200,
                    data_classes=[],
                    created_at=old,
                )
            )
        session.add(
            UsageEvent(
                id=new_id("use"),
                request_id=None,
                user_id=None,
                api_key_id=None,
                consumer="pipeline",
                role="verify",
                provider="deepseek",
                model="deepseek-chat",
                tokens_in=5,
                tokens_out=1,
                cost_usd=0.0001,
                cost_estimated=False,
                latency_ms=10,
                status=200,
                data_classes=[],
                created_at=recent,
            )
        )
        await session.commit()
    async with app.state.db.session_factory() as session:
        report = await run_retention(session, settings, dry_run=True)
    assert report.dry_run is True
    assert report.contexts_redacted == 1
    assert report.job_payloads_redacted == 1
    assert report.usage_events_rolled_up == 2
    assert report.audit_entries_deleted == 1
    async with app.state.db.session_factory() as session:
        untouched = await session.get(Result, result_id)
        assert untouched is not None
        assert untouched.input["context"] is not None
        untouched_job = await session.get(Job, surviving_job_id)
        assert untouched_job is not None
        assert untouched_job.payload["text"] == "A retained claim."
        dry_audit = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "retention_run",
                        AuditLog.detail["dry_run"].astext == "true",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(dry_audit) == 1
        assert await session.get(JobEvent, job_event_id) is not None
        assert await session.get(AuditLog, old_audit_id) is not None
    async with app.state.db.session_factory() as session:
        report = await run_retention(session, settings)
    assert report.usage_events_rolled_up == 2
    assert report.usage_events_deleted == 2
    assert report.contexts_redacted == 1
    assert report.job_events_deleted == 1
    assert report.jobs_deleted == 1
    assert report.job_payloads_redacted == 1
    assert report.audit_entries_deleted == 1
    async with app.state.db.session_factory() as session:
        result = await session.get(Result, result_id)
        assert await session.get(AuditLog, old_audit_id) is None
        assert result is not None
        assert result.input["text"] == "A retained claim."
        assert result.input["context"] is None
        assert result.input["context_redacted"] is True
        assert await session.get(Job, old_job_id) is None
        retained_job = await session.get(Job, surviving_job_id)
        assert retained_job is not None
        assert retained_job.payload == {}
        assert retained_job.state == "done"
        assert retained_job.result_id == result_id
        rollups = (await session.execute(select(UsageRollup))).scalars().all()
        assert len(rollups) == 1
        assert rollups[0].events == 2
        assert rollups[0].tokens_in == 200
        assert rollups[0].tokens_out == 20
        assert float(rollups[0].cost_usd) == pytest.approx(0.002)
        remaining_events = (await session.execute(select(UsageEvent))).scalars().all()
        assert len(remaining_events) == 1
        assert remaining_events[0].created_at == recent


@pytest.mark.asyncio
async def test_retention_status_and_run_are_exposed_to_config_managers(
    app: Any, client: Any
) -> None:
    old = utcnow() - timedelta(days=200)
    async with app.state.db.session_factory() as session:
        job = Job(
            id=new_id("job"),
            kind="check",
            state="done",
            payload={"text": "A retained claim.", "context": {"messages": []}},
            progress=1.0,
            created_at=old,
            started_at=old,
            finished_at=old,
        )
        session.add(job)
        await session.flush()
        session.add(
            Result(
                id=new_id("fc"),
                job_id=job.id,
                version=1,
                status="complete",
                preliminary=False,
                turn_type="new_claim",
                input={
                    "type": "text",
                    "text": "A retained claim.",
                    "context": {"messages": [{"role": "user", "content": "private"}]},
                },
                detected_language="en",
                response_language="en",
                overall_verdict="true",
                statements=[],
                evidence=[],
                contradictions=[],
                argument_issues=[],
                clarification_questions=[],
                warnings=[],
                moderation={},
                pipeline={},
                created_at=old,
                completed_at=old,
                deleted=False,
            )
        )
        await session.commit()
        result_id = (
            await session.execute(select(Result.id).where(Result.created_at == old))
        ).scalar_one()

    status_response = await client.get("/v1/config/retention")
    assert status_response.status_code == 200
    status = status_response.json()
    assert status["context_retention_days"] == 90
    assert status["audit_retention_days"] == 365
    assert status["contexts_due"] >= 1
    assert status["job_payloads_due"] >= 1
    assert status["audit_entries_due"] >= 0
    assert status["last_run_at"] is None

    dry = await client.post("/v1/config/retention/run", json={"dry_run": True})
    assert dry.status_code == 200
    assert dry.json()["dry_run"] is True
    assert dry.json()["contexts_redacted"] >= 1
    assert dry.json()["job_payloads_redacted"] >= 1

    async with app.state.db.session_factory() as session:
        kept = (await session.execute(select(Result).where(Result.id == result_id))).scalar_one()
        assert kept.input["context"] is not None

    real = await client.post("/v1/config/retention/run", json={"dry_run": False})
    assert real.status_code == 200
    assert real.json()["dry_run"] is False
    assert real.json()["job_payloads_redacted"] >= 1

    async with app.state.db.session_factory() as session:
        redacted = (
            await session.execute(select(Result).where(Result.id == result_id))
        ).scalar_one()
        assert redacted.input["context"] is None
        assert redacted.input["context_redacted"] is True
        audit = (
            (
                await session.execute(
                    select(AuditLog)
                    .where(AuditLog.action == "retention_run")
                    .order_by(AuditLog.created_at.desc())
                )
            )
            .scalars()
            .first()
        )
        assert audit is not None
        assert audit.actor_type == "user"
        assert audit.actor_id is not None

    after = await client.get("/v1/config/retention")
    assert after.status_code == 200
    assert after.json()["last_run_at"] is not None
    assert after.json()["last_run"]["dry_run"] is False
    assert after.json()["last_run"]["job_payloads_redacted"] >= 1
