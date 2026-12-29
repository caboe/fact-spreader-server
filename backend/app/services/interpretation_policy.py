# SPDX-License-Identifier: AGPL-3.0-or-later
"""The instance interpretation policy: context-only (default) or gate-eligible."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import InterpretationPolicy
from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, Instance

DEFAULT_INTERPRETATION_POLICY = InterpretationPolicy.CONTEXT_ONLY


@dataclass(frozen=True)
class InterpretationPolicySetting:
    policy: InterpretationPolicy
    default_policy: InterpretationPolicy = DEFAULT_INTERPRETATION_POLICY
    updated_at: datetime | None = None
    updated_by: str | None = None


def effective_interpretation_policy(instance: Instance | None) -> InterpretationPolicy:
    """Resolve the stored policy; NULL and a corrupt value fall back to context-only."""
    if instance is None or not instance.interpretation_policy:
        return DEFAULT_INTERPRETATION_POLICY
    try:
        return InterpretationPolicy(instance.interpretation_policy)
    except ValueError:
        return DEFAULT_INTERPRETATION_POLICY


async def read_interpretation_policy(session: AsyncSession) -> InterpretationPolicySetting:
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        return InterpretationPolicySetting(policy=DEFAULT_INTERPRETATION_POLICY)
    return InterpretationPolicySetting(
        policy=effective_interpretation_policy(instance),
        updated_at=instance.interpretation_policy_updated_at,
        updated_by=instance.interpretation_policy_updated_by,
    )


async def set_interpretation_policy(
    session: AsyncSession,
    *,
    policy: InterpretationPolicy,
    note: str | None,
    actor_id: str | None,
) -> InterpretationPolicySetting:
    """Store the policy and audit it; a same-value write is a no-op. The caller commits."""
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        raise ValueError("The instance has not been initialised yet.")
    previous = effective_interpretation_policy(instance)
    if policy is previous:
        return InterpretationPolicySetting(
            policy=previous,
            updated_at=instance.interpretation_policy_updated_at,
            updated_by=instance.interpretation_policy_updated_by,
        )
    now = utcnow()
    instance.interpretation_policy = policy.value
    instance.interpretation_policy_updated_at = now
    instance.interpretation_policy_updated_by = actor_id
    instance.updated_at = now
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user" if actor_id else "system",
            action="interpretation_policy_changed",
            object_type="instance",
            object_id=instance.id,
            detail={"policy": policy.value, "previous_policy": previous.value, "note": note},
            created_at=now,
        )
    )
    await session.commit()
    return InterpretationPolicySetting(policy=policy, updated_at=now, updated_by=actor_id)
