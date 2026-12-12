# SPDX-License-Identifier: AGPL-3.0-or-later
"""Direct indexing for trusted submitters (PROTOCOL §8.5, D155).

Two independent keys must be on: the instance mode and the submitter's account flag.
Neither is a permission, neither defaults on, and every change is audited. The decision
itself is a pure function over plain data so the full guard order is unit-tested without a
database; this module only loads the policy, the decision inputs and applies the approval.

Four-eyes suspends the stored mode at request time ("effective = enabled and not
four_eyes"), mirroring the peer "approval_mode = auto" suspension (D106). Turning
four-eyes on never clears the stored mode: the mode resumes when four-eyes is off again.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.ids import new_id, utcnow
from app.db.models import AuditLog, Document, Instance, User
from app.db.models import Job as JobRow
from app.services.federation.changes import record_document_change
from app.services.four_eyes import effective_four_eyes

# A warning outside this allowlist blocks direct indexing, including one added by a future
# caller. The allowlist is deliberately fail-closed: an unknown warning is not trusted.
DIRECT_INDEX_WARNING_ALLOWLIST = frozenset({"low_source_grade", "unsupported_language"})

# The editorial detail says why no editor saw this document (PROTOCOL §8.5).
DIRECT_INDEX_NOTE = "Direct indexing: licence confirmed by the submitter."

SuspendedReason = Literal["four_eyes"]


@dataclass(frozen=True)
class DirectIndexPolicy:
    """The stored mode, its effective value and the last change."""

    enabled: bool
    effective: bool
    suspended_reason: SuspendedReason | None = None
    updated_at: datetime | None = None
    updated_by: str | None = None


def policy_from_instance(instance: Instance | None, *, four_eyes: bool) -> DirectIndexPolicy:
    """The policy a request sees; a missing instance has never enabled the mode."""
    enabled = bool(instance.direct_index_enabled) if instance is not None else False
    suspended: SuspendedReason | None = "four_eyes" if enabled and four_eyes else None
    return DirectIndexPolicy(
        enabled=enabled,
        effective=enabled and not four_eyes,
        suspended_reason=suspended,
        updated_at=instance.direct_index_updated_at if instance is not None else None,
        updated_by=instance.direct_index_updated_by if instance is not None else None,
    )


async def read_policy(session: AsyncSession, settings: Settings) -> DirectIndexPolicy:
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    four_eyes = await effective_four_eyes(session, settings)
    return policy_from_instance(instance, four_eyes=four_eyes.enabled)


async def set_enabled(
    session: AsyncSession,
    settings: Settings,
    *,
    enabled: bool,
    note: str | None,
    actor_id: str | None,
) -> DirectIndexPolicy:
    """Store the mode and audit a change; a same-value write is a no-op.

    The caller commits. "actor_id" is the administrator who saved the value; the CLI
    passes None, which is recorded as the system actor. Enabling while four-eyes is on
    is accepted and audited but reports "effective = false" (PROTOCOL §8.5).
    """
    instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
    if instance is None:
        raise ValueError("The instance has not been initialised yet.")
    previous = bool(instance.direct_index_enabled)
    if enabled == previous:
        four_eyes = await effective_four_eyes(session, settings)
        return policy_from_instance(instance, four_eyes=four_eyes.enabled)
    now = utcnow()
    four_eyes = await effective_four_eyes(session, settings)
    effective = enabled and not four_eyes.enabled
    suspended: SuspendedReason | None = "four_eyes" if enabled and four_eyes.enabled else None
    instance.direct_index_enabled = enabled
    instance.direct_index_updated_at = now
    instance.direct_index_updated_by = actor_id
    instance.updated_at = now
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=actor_id,
            actor_type="user" if actor_id else "system",
            action="direct_index_changed",
            object_type="instance",
            object_id=instance.id,
            detail={
                "enabled": enabled,
                "previous_enabled": previous,
                "effective_after": effective,
                "suspended_reason": suspended,
                "note": note,
            },
            created_at=now,
        )
    )
    await session.commit()
    return DirectIndexPolicy(
        enabled=enabled,
        effective=effective,
        suspended_reason=suspended,
        updated_at=now,
        updated_by=actor_id,
    )


def direct_index_reason(
    *,
    mode_enabled: bool,
    four_eyes: bool,
    user_allowed: bool,
    user_totp_enabled: bool,
    license_confirmed: bool,
    force: bool,
    document_state: str,
    duplicate_of: str | None,
    source_quality_basis: dict[str, Any] | None,
    warning_codes: Iterable[str],
) -> str | None:
    """The first failed condition in the contractual order, or None to approve.

    The order is deterministic and part of the API contract (PROTOCOL §8.5): the response
    names exactly one reason and the tests pin the order. A refused decision never rejects
    the upload; the document stays in the editorial queue.
    """
    if not mode_enabled:
        return "mode_disabled"
    if four_eyes:
        return "four_eyes"
    if not user_allowed:
        return "not_allowed"
    if not user_totp_enabled:
        return "totp_required"
    if not license_confirmed:
        return "license_not_confirmed"
    if force:
        return "force_not_supported"
    if document_state == "duplicate" or duplicate_of:
        return "duplicate"
    if document_state not in {"ready", "warning"}:
        return "not_eligible_state"
    if (source_quality_basis or {}).get("source") == "document_override":
        return "source_quality_override"
    if any(code not in DIRECT_INDEX_WARNING_ALLOWLIST for code in warning_codes):
        return "blocking_warning"
    return None


async def apply_direct_approval(
    session: AsyncSession,
    *,
    document: Document,
    user: User,
    instance: Instance,
    warning_codes: list[str],
    batch: bool = False,
) -> JobRow:
    """Set the direct approval, queue the index job and write the audit row.

    The caller commits with the submission's other rows. The publisher-resolved grade and
    basis stay untouched: a submitter's "source_quality_override" would have blocked the
    decision, and the direct path never records an editorial "document_override".
    """
    now = utcnow()
    document.state = "approved"
    document.approved_by = user.id
    document.approved_at = now
    document.approval_method = "direct"
    if not document.notes:
        document.notes = DIRECT_INDEX_NOTE
    document.updated_at = now
    await record_document_change(session, document=document)
    job = JobRow(
        id=new_id("job"),
        kind="document_index",
        state="queued",
        payload={"document_id": document.id, "version": document.version},
        progress=0.0,
        user_id=user.id,
        created_at=now,
    )
    session.add(job)
    detail: dict[str, Any] = {
        "approval_method": "direct",
        "direct_index": True,
        "license_confirmed": True,
        "source_quality": document.source_quality,
        "warning_codes": list(warning_codes),
        "duplicate_check": "passed",
        "direct_index_allowed_by": user.direct_index_allowed_by,
        "instance_direct_index_updated_by": instance.direct_index_updated_by,
    }
    if batch:
        detail["batch"] = True
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=user.id,
            actor_type="user",
            action="document_approved",
            object_type="document",
            object_id=document.id,
            detail=detail,
            created_at=now,
        )
    )
    return job
