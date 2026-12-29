"""Document roles, the interpretation policy and the removal flows (interpretations plan)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.db.models import AuditLog, Document, DocumentChange, DocumentVersion, Instance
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
