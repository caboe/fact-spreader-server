# SPDX-License-Identifier: AGPL-3.0-or-later
"""The instance-level four-eyes approval policy.

An unset instance value keeps the deployment default from ``FOUR_EYES_ENABLED``; once an
operator sets it, the instance value wins and the change is audited. Keeping the unset
state distinct from ``False`` lets an existing deployment keep its environment default.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, FederationPeer, Instance


@dataclass(frozen=True)
class FourEyes:
    enabled: bool
    source: Literal["instance", "environment"]


async def effective_four_eyes(session: AsyncSession, settings: Settings) -> FourEyes:
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is not None and instance.four_eyes_enabled is not None:
        return FourEyes(enabled=bool(instance.four_eyes_enabled), source="instance")
    return FourEyes(enabled=settings.four_eyes_enabled, source="environment")


async def set_four_eyes(
    session: AsyncSession,
    settings: Settings,
    *,
    enabled: bool,
    actor_id: str | None,
) -> FourEyes:
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        raise ValueError("The instance has not been initialised yet.")
    previous = await effective_four_eyes(session, settings)
    instance.four_eyes_enabled = enabled
    instance.updated_at = utcnow()
    suspended: list[str] = []
    if enabled:
        suspended = list(
            (
                await session.execute(
                    select(FederationPeer.id).where(
                        FederationPeer.approval_mode == "auto",
                        FederationPeer.status == "active",
                    )
                )
            )
            .scalars()
            .all()
        )
    detail: dict[str, object] = {
        "enabled": enabled,
        "previous_enabled": previous.enabled,
        "previous_source": previous.source,
        "suspended_auto_peers": suspended,
    }
    if enabled and instance.direct_index_enabled:
        # The stored mode stays on; the request-time policy reports the suspension, and
        # turning four-eyes off resumes it without a second direct-index audit row.
        detail["suspended_direct_index"] = True
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user",
            action="four_eyes_changed",
            object_type="instance",
            object_id=instance.id,
            detail=detail,
            created_at=utcnow(),
        )
    )
    await session.commit()
    return FourEyes(enabled=enabled, source="instance")
