# SPDX-License-Identifier: AGPL-3.0-or-later
"""The instance-level gate minimum source grade (PURPOSE §3.1, PROTOCOL §2.5, D145).

The gate itself stays a pure function over plain data (AGENTS.md hard invariant 2); this
service only resolves the parameter it receives. An unset instance value means "never
saved" and resolves to the default B, which is what an instance that never touches the
setting keeps. A change is audited and affects new checks only: stored grades, documents
and results are never rewritten.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, Instance
from app.pipeline.gate import DEFAULT_GATE_MIN_QUALITY
from app.services.publishers import GRADE_RANK


@dataclass(frozen=True)
class GatePolicy:
    min_quality: str
    default_min_quality: str = DEFAULT_GATE_MIN_QUALITY
    updated_at: datetime | None = None
    updated_by: str | None = None


def effective_gate_min_quality(instance: Instance | None) -> str:
    """The value a new check uses; NULL means the instance never saved the setting."""
    if instance is None or not instance.gate_min_quality:
        return DEFAULT_GATE_MIN_QUALITY
    return instance.gate_min_quality


def stricter(first: str, second: str) -> str:
    """The higher grade of two (A is the strictest), so a floor is never lowered."""
    return first if GRADE_RANK.get(first, 0) >= GRADE_RANK.get(second, 0) else second


async def read_gate_policy(session: AsyncSession) -> GatePolicy:
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        return GatePolicy(min_quality=DEFAULT_GATE_MIN_QUALITY)
    return GatePolicy(
        min_quality=effective_gate_min_quality(instance),
        updated_at=instance.gate_min_quality_updated_at,
        updated_by=instance.gate_min_quality_updated_by,
    )


async def set_gate_min_quality(
    session: AsyncSession,
    *,
    grade: str,
    note: str | None,
    actor_id: str | None,
) -> GatePolicy:
    """Store the value and audit the change; a same-value write is a no-op.

    The caller commits. actor_id is the user who saved the value; the CLI passes None,
    which is recorded as a system actor. The first-run setup passes the setup admin's id.
    """
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        raise ValueError("The instance has not been initialised yet.")
    previous = effective_gate_min_quality(instance)
    if grade == previous:
        return GatePolicy(
            min_quality=previous,
            updated_at=instance.gate_min_quality_updated_at,
            updated_by=instance.gate_min_quality_updated_by,
        )
    now = utcnow()
    instance.gate_min_quality = grade
    instance.gate_min_quality_updated_at = now
    instance.gate_min_quality_updated_by = actor_id
    instance.updated_at = now
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user" if actor_id else "system",
            action="gate_min_quality_changed",
            object_type="instance",
            object_id=instance.id,
            detail={
                "min_quality": grade,
                "previous_min_quality": previous,
                "note": note,
            },
            created_at=now,
        )
    )
    await session.commit()
    return GatePolicy(min_quality=grade, updated_at=now, updated_by=actor_id)
