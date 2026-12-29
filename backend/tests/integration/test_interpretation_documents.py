"""Document roles, the interpretation policy and the removal flows (interpretations plan)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.contracts.api import Evidence, Provenance
from app.core.ids import new_id, sha256_text, utcnow
from app.db.models import (
    AuditLog,
    Document,
    DocumentChange,
    DocumentVersion,
    Instance,
    Result,
)
from app.db.models import Job as JobRow
from sqlalchemy import func, select

from tests.fakes import FakeLightRAG


def _body(text: str, *, role: str = "evidence") -> dict[str, Any]:
    return {
        "input": {"type": "text", "text": text},
        "metadata": {
            "title": "Short note",
            "publisher": "Own notes",
            "license": "own work",
            "redistribution": "full_text",
            "language": "en",
            "document_role": role,
        },
    }


def _approval(*, role: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "license_confirmed": True,
        "redistribution": "full_text",
        "source_quality": "B",
    }
    if role is not None:
        body["document_role"] = role
    return body


@pytest.mark.asyncio
async def test_a_text_submission_carries_its_document_role_and_role_change_is_a_tombstone(
    app: Any, client: httpx.AsyncClient
) -> None:
    """The document role is a real field, filterable, auditable and export-visible."""
    submitted = await client.post(
        "/v1/documents", json=_body("A short personal reading of the housing figures.")
    )
    assert submitted.status_code == 202, submitted.text
    payload = submitted.json()["document"]
    assert payload["document_role"] == "evidence"

    interpretation = await client.post(
        "/v1/documents",
        json=_body("My reading: the coverage hid the base rate.", role="interpretation"),
    )
    assert interpretation.status_code == 202, interpretation.text
    assert interpretation.json()["document"]["document_role"] == "interpretation"
    interpretation_id = interpretation.json()["document"]["id"]

    filtered = await client.get(
        "/v1/review/queue", params={"state": "all", "document_role": "interpretation"}
    )
    assert filtered.status_code == 200, filtered.text
    assert [item["id"] for item in filtered.json()["data"]] == [interpretation_id]

    # The editor confirms the role at approval by leaving it unchanged.
    approved = await client.post(f"/v1/documents/{interpretation_id}/approve", json=_approval())
    assert approved.status_code == 200, approved.text
    assert approved.json()["document_role"] == "interpretation"

    # Becoming evidence is an ordinary change; its row is visible to default exports.
    changed = await client.patch(
        f"/v1/documents/{interpretation_id}/role", json={"document_role": "evidence"}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["document_role"] == "evidence"
    async with app.state.db.session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(DocumentChange)
                    .where(DocumentChange.document_id == interpretation_id)
                    .order_by(DocumentChange.seq)
                )
            )
            .scalars()
            .all()
        )
    assert rows[-1].document_role == "evidence" and not rows[-1].deleted

    # Leaving evidence for interpretation writes a tombstone in the evidence export scope.
    changed_back = await client.patch(
        f"/v1/documents/{interpretation_id}/role", json={"document_role": "interpretation"}
    )
    assert changed_back.status_code == 200, changed_back.text
    assert changed_back.json()["document_role"] == "interpretation"
    async with app.state.db.session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(DocumentChange)
                    .where(DocumentChange.document_id == interpretation_id)
                    .order_by(DocumentChange.seq)
                )
            )
            .scalars()
            .all()
        )
        audits = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.object_id == interpretation_id,
                        AuditLog.action == "document_role_changed",
                    )
                )
            )
            .scalars()
            .all()
        )
    assert any(row.document_role == "evidence" and row.deleted for row in rows)
    assert rows[-1].document_role == "interpretation" and not rows[-1].deleted
    assert len(audits) == 2

    # An explicit role change at approval is honoured and audited in the approval detail.
    other = await client.post("/v1/documents", json=_body("Another note."))
    other_id = other.json()["document"]["id"]
    other_approved = await client.post(
        f"/v1/documents/{other_id}/approve", json=_approval(role="interpretation")
    )
    assert other_approved.status_code == 200, other_approved.text
    assert other_approved.json()["document_role"] == "interpretation"


@pytest.mark.asyncio
async def test_a_withdrawn_document_can_go_back_to_review_or_be_deleted_permanently(
    app: Any, client: httpx.AsyncClient
) -> None:
    """Withdraw is reversible to the review queue; only a withdrawn document can be purged."""
    submission = await client.post("/v1/documents", json=_body("Rents rose in 2025."))
    document_id = submission.json()["document"]["id"]
    assert (
        await client.post(f"/v1/documents/{document_id}/approve", json=_approval())
    ).status_code == 200
    app.state.lightrag = FakeLightRAG(document_id=document_id, passage="Rents rose in 2025.")

    withdrawn = await client.post(
        f"/v1/documents/{document_id}/withdraw", json={"reason": "needs another look"}
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["state"] == "withdrawn"

    too_early = await client.post(f"/v1/documents/{document_id}/reopen")
    assert too_early.status_code == 200, too_early.text
    reopened = too_early.json()
    assert reopened["state"] in {"ready", "warning"}
    assert reopened["approval"] is None

    second = await client.post(f"/v1/documents/{document_id}/approve", json=_approval())
    assert second.status_code == 200, second.text
    await client.post(f"/v1/documents/{document_id}/withdraw", json={"reason": "remove"})

    purged = await client.post(
        f"/v1/documents/{document_id}/purge", json={"reason": "permanent removal"}
    )
    assert purged.status_code == 204, purged.text
    assert (await client.get(f"/v1/documents/{document_id}")).status_code == 404
    async with app.state.db.session_factory() as session:
        assert await session.get(Document, document_id) is None
        versions = (
            await session.execute(
                select(func.count(DocumentVersion.id)).where(
                    DocumentVersion.document_id == document_id
                )
            )
        ).scalar_one()
        assert versions == 0
        tombstones = (
            (
                await session.execute(
                    select(DocumentChange).where(DocumentChange.document_id == document_id)
                )
            )
            .scalars()
            .all()
        )
        assert tombstones, "the export tombstone must survive the permanent delete"
        audits = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.object_id == document_id, AuditLog.action == "document_purged"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(audits) == 1
        queued = (
            await session.execute(
                select(func.count(JobRow.id)).where(
                    JobRow.kind == "document_index",
                    JobRow.payload["document_id"].astext == document_id,
                    JobRow.state.in_(("queued", "running")),
                )
            )
        ).scalar_one()
        assert queued == 0


@pytest.mark.asyncio
async def test_the_admin_interpretation_policy_switch_is_audited_and_defaults_to_context_only(
    app: Any, client: httpx.AsyncClient
) -> None:
    current = await client.get("/v1/config/interpretations")
    assert current.status_code == 200, current.text
    assert current.json()["policy"] == "context_only"

    changed = await client.put(
        "/v1/config/interpretations",
        json={"policy": "evidence", "note": "test switch"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["policy"] == "evidence"
    assert changed.json()["updated_by"]

    async with app.state.db.session_factory() as session:
        instance = (await session.execute(select(Instance).limit(1))).scalar_one()
        assert instance.interpretation_policy == "evidence"
        audit = (
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.action == "interpretation_policy_changed")
                )
            )
            .scalars()
            .one()
        )
        assert audit.detail["policy"] == "evidence"
        assert audit.detail["previous_policy"] == "context_only"

    back = await client.put("/v1/config/interpretations", json={"policy": "context_only"})
    assert back.status_code == 200, back.text
    assert back.json()["policy"] == "context_only"


@pytest.mark.asyncio
async def test_an_imported_withdrawn_document_cannot_be_purged(
    app: Any, client: httpx.AsyncClient
) -> None:
    """#4: purging an imported row removed the FED-9 refusal marker for auto adoption."""
    document_id = new_id("doc")
    async with app.state.db.session_factory() as session:
        session.add(
            Document(
                id=document_id,
                title="Peer evidence",
                publisher="Peer Press",
                authors=[],
                source_quality="B",
                source_quality_basis={"source": "peer_declared"},
                domain_tags=[],
                language="en",
                license="CC-BY-4.0",
                redistribution="full_text",
                origin_instance_id="inst_origin_peer",
                origin_document_id="doc_origin_peer",
                origin_version=1,
                via_instance_id="inst_origin_peer",
                content_hash=sha256_text("Peer evidence body"),
                state="withdrawn",
                version=1,
                content_type="text/markdown",
                document_role="evidence",
                warnings=[],
                figures=[],
                deleted=False,
                notes="peer_withdrawal",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        session.add(
            DocumentVersion(
                id=new_id("ver"),
                document_id=document_id,
                version=1,
                content_hash=sha256_text("Peer evidence body"),
                content_md="Peer evidence body",
                size_bytes=18,
                created_at=utcnow(),
            )
        )
        await session.commit()

    response = await client.post(
        f"/v1/documents/{document_id}/purge", json={"reason": "purge import"}
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "invalid_state"
    fetched = await client.get(f"/v1/documents/{document_id}")
    assert fetched.status_code == 200
    assert fetched.json()["state"] == "withdrawn"


@pytest.mark.asyncio
async def test_a_report_marks_withdrawn_and_purged_sources_as_withdrawn(
    app: Any, client: httpx.AsyncClient
) -> None:
    """#6 (backend contract): load_response flags withdrawn and purged evidence sources."""
    from app.services.checks import load_response

    submission = await client.post("/v1/documents", json=_body("Rents rose by 4 percent."))
    document_id = submission.json()["document"]["id"]
    assert (
        await client.post(f"/v1/documents/{document_id}/approve", json=_approval())
    ).status_code == 200
    app.state.lightrag = FakeLightRAG(document_id=document_id, passage="Rents rose by 4 percent.")

    provenance = Provenance(
        document_id=document_id,
        document_version=1,
        title="Short note",
        publisher="Own notes",
        source_quality="B",
        source_quality_basis={"source": "shipped_list"},
        language="en",
        origin_instance_id=document_id,
        origin_document_id=document_id,
    )
    evidence = Evidence(
        id="E1",
        evidence_id="ev_1",
        passage="Rents rose by 4 percent.",
        passage_language="en",
        passage_hash=sha256_text("Rents rose by 4 percent."),
        independence_key="own",
        provenance=provenance,
    )
    result_id = new_id("res")
    async with app.state.db.session_factory() as session:
        job = JobRow(
            id=new_id("job"),
            kind="check",
            state="done",
            payload={},
            progress=1.0,
            created_at=utcnow(),
            finished_at=utcnow(),
        )
        session.add(job)
        await session.flush()
        session.add(
            Result(
                id=result_id,
                job_id=job.id,
                version=1,
                status="complete",
                preliminary=False,
                turn_type="new_claim",
                input={"type": "text", "text": "Rents rose."},
                detected_language="en",
                response_language="en",
                overall_verdict="true",
                statements=[],
                evidence=[evidence.model_dump(mode="json")],
                contradictions=[],
                argument_issues=[],
                clarification_questions=[],
                warnings=[],
                moderation={},
                pipeline={"corpus_version": "sha256:test", "config_hash": "sha256:test"},
                created_at=utcnow(),
                completed_at=utcnow(),
                deleted=False,
            )
        )
        row = await session.get(Document, document_id)
        assert row is not None
        row.state = "indexed"
        await session.commit()
        live = await load_response(session, result_id)
        assert live is not None
        assert live.result.evidence[0].provenance.withdrawn is False

    async with app.state.db.session_factory() as session:
        row = await session.get(Document, document_id)
        assert row is not None
        row.state = "withdrawn"
        await session.commit()
        withdrawn = await load_response(session, result_id)
        assert withdrawn is not None
        assert withdrawn.result.evidence[0].provenance.withdrawn is True

    assert (
        await client.post(
            f"/v1/documents/{document_id}/purge", json={"reason": "purge after withdraw"}
        )
    ).status_code == 204
    async with app.state.db.session_factory() as session:
        purged = await load_response(session, result_id)
        assert purged is not None
        assert purged.result.evidence[0].provenance.withdrawn is True
