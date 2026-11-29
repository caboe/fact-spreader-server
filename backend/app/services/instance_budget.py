# SPDX-License-Identifier: AGPL-3.0-or-later
"""The instance-wide monthly budget shown and edited in admin settings.

The instance ceiling is the outer limit; role and user ceilings can only tighten it. The
status includes month-to-date spend so an operator can see the remaining headroom without
opening the usage screen.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, Instance, UsageEvent


class InstanceBudgetError(RuntimeError):
    pass


@dataclass(frozen=True)
class InstanceBudget:
    monthly_budget_usd: float
    spent_usd: float
    remaining_usd: float


def _month_start() -> datetime:
    return datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def get_instance_budget(session: AsyncSession) -> InstanceBudget:
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        raise InstanceBudgetError("The instance has not been initialised yet.")
    start = _month_start()
    spent = (
        await session.execute(
            select(func.coalesce(func.sum(UsageEvent.cost_usd), 0)).where(
                UsageEvent.created_at >= start
            )
        )
    ).scalar_one()
    budget = float(instance.monthly_budget_usd)
    spent_value = float(spent)
    return InstanceBudget(
        monthly_budget_usd=budget,
        spent_usd=round(spent_value, 6),
        remaining_usd=round(budget - spent_value, 6),
    )


async def set_instance_budget(
    session: AsyncSession,
    *,
    monthly_budget_usd: float,
    actor_id: str | None,
) -> InstanceBudget:
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        raise InstanceBudgetError("The instance has not been initialised yet.")
    previous = instance.monthly_budget_usd
    instance.monthly_budget_usd = Decimal(str(monthly_budget_usd)).quantize(Decimal("0.000001"))
    instance.updated_at = utcnow()
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user",
            action="instance_budget_changed",
            object_type="instance",
            object_id=instance.id,
            detail={
                "previous_usd": float(previous),
                "monthly_budget_usd": monthly_budget_usd,
            },
            created_at=utcnow(),
        )
    )
    await session.commit()
    return await get_instance_budget(session)
