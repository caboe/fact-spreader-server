# SPDX-License-Identifier: AGPL-3.0-or-later
"""Semantic claim cache scoping by interpretation policy on real Postgres (PROTOCOL §2.5)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from app.core.ids import new_id, utcnow
from app.db.models import Job as JobRow
from app.db.models import Result
from app.services.claim_cache import lookup, remember
from sqlalchemy import text

pytestmark = pytest.mark.integration


class _FixedEmbedder:
    async def embed(self, text_value: str, *, user_id: str | None = None) -> list[float]:
        return [1.0] + [0.0] * 1023


@pytest.mark.asyncio
async def test_claim_cache_lookup_and_remember_are_isolated_by_interpretation_policy(
    app: Any,
) -> None:
    """A cached result written under `evidence` is never served to `context_only` or vice versa.

    Also guards `remember`'s DELETE: replacing an entry for one policy must not delete
    the other policy's entry for the same claim text.
    """
    corpus_version = f"sha256:policy-test-{uuid4().hex[:12]}"
    claim = f"Policy cache claim {uuid4().hex[:8]}"
    ids = [new_id("res") for _ in range(3)]
    job_id = new_id("job")

    async with app.state.db.session_factory() as session:
        session.add(
            JobRow(
                id=job_id,
                kind="check",
                state="done",
                payload={},
                progress=1.0,
                created_at=utcnow(),
                finished_at=utcnow(),
            )
        )
        await session.flush()
        for rid in ids:
            session.add(
                Result(
                    id=rid,
                    job_id=job_id,
                    version=1,
                    status="complete",
                    preliminary=True,
                    turn_type="new_claim",
                    input={"type": "text", "text": claim},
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
                    created_at=utcnow(),
                    completed_at=utcnow(),
                    deleted=False,
                )
            )
        await session.commit()

    embedder = _FixedEmbedder()
    try:
        async with app.state.db.session_factory() as session:
            await remember(
                session,
                embedder,  # type: ignore[arg-type]
                claim=claim,
                language="en",
                corpus_version=corpus_version,
                gate_min_quality="B",
                result_id=ids[0],
                user_id=None,
                interpretation_policy="context_only",
            )
            await remember(
                session,
                embedder,  # type: ignore[arg-type]
                claim=claim,
                language="en",
                corpus_version=corpus_version,
                gate_min_quality="B",
                result_id=ids[1],
                user_id=None,
                interpretation_policy="evidence",
            )
            await session.commit()

            common = {
                "claim": claim,
                "language": "en",
                "corpus_version": corpus_version,
                "gate_min_quality": "B",
                "threshold": 0.99,
                "user_id": None,
            }
            ctx_hit = await lookup(
                session, embedder, interpretation_policy="context_only", **common
            )  # type: ignore[arg-type]
            assert ctx_hit is not None and ctx_hit[0].id == ids[0]
            ev_hit = await lookup(session, embedder, interpretation_policy="evidence", **common)  # type: ignore[arg-type]
            assert ev_hit is not None and ev_hit[0].id == ids[1]
            default_hit = await lookup(session, embedder, **common)  # type: ignore[arg-type]
            assert default_hit is not None and default_hit[0].id == ids[0]

            # Re-remembering the same claim under context_only replaces only that scope.
            await remember(
                session,
                embedder,  # type: ignore[arg-type]
                claim=claim,
                language="en",
                corpus_version=corpus_version,
                gate_min_quality="B",
                result_id=ids[2],
                user_id=None,
                interpretation_policy="context_only",
            )
            await session.commit()
            new_ctx_hit = await lookup(
                session, embedder, interpretation_policy="context_only", **common
            )  # type: ignore[arg-type]
            assert new_ctx_hit is not None and new_ctx_hit[0].id == ids[2]
            ev_hit_after = await lookup(
                session, embedder, interpretation_policy="evidence", **common
            )  # type: ignore[arg-type]
            assert ev_hit_after is not None and ev_hit_after[0].id == ids[1]
    finally:
        async with app.state.db.session_factory() as session:
            await session.execute(
                text("DELETE FROM claim_cache WHERE corpus_version = :cv"),
                {"cv": corpus_version},
            )
            await session.execute(
                text("DELETE FROM results WHERE id = ANY(:ids)"),
                {"ids": ids},
            )
            await session.execute(text("DELETE FROM jobs WHERE id = :jid"), {"jid": job_id})
            await session.commit()
