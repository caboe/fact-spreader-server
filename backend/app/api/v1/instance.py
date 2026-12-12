"""Public instance identity (PROTOCOL §3.1, §17.2)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from app.contracts.api import FederationInfo, FederationKeyInfo, InstanceInfo
from app.core.errors import AppError
from app.db.models import Document, Instance, InstanceSigningKey
from app.services import direct_index
from app.services.federation import FEDERATION_PROTOCOL_VERSION
from app.services.federation.identity import ensure_instance_key
from app.services.four_eyes import effective_four_eyes

router = APIRouter(tags=["instance"])


@router.get("/v1/instance", response_model=InstanceInfo)
async def instance_info(request: Request) -> InstanceInfo:
    settings = request.app.state.settings
    async with request.app.state.db.session_factory() as session:
        instance = (await session.execute(select(Instance).limit(1))).scalar_one_or_none()
        if instance is None:
            raise AppError(
                503,
                "setup_required",
                "The instance has not been initialised yet.",
            )
        document_count = (
            await session.execute(
                select(func.count(Document.id)).where(
                    Document.deleted.is_(False), Document.state.in_(["approved", "indexed"])
                )
            )
        ).scalar_one()
        key_rows = list(
            (
                await session.execute(
                    select(InstanceSigningKey).order_by(InstanceSigningKey.created_at)
                )
            )
            .scalars()
            .all()
        )
        if not key_rows:
            # A v1 database that never reached the startup hook (or a setup path that
            # predates the key) gets its pair here; the advisory lock makes it idempotent.
            await ensure_instance_key(session, settings)
            await session.commit()
            key_rows = list(
                (
                    await session.execute(
                        select(InstanceSigningKey).order_by(InstanceSigningKey.created_at)
                    )
                )
                .scalars()
                .all()
            )
        four_eyes = await effective_four_eyes(session, settings)
        direct = direct_index.policy_from_instance(instance, four_eyes=four_eyes.enabled)
    return InstanceInfo(
        instance_id=instance.id,
        name=instance.name,
        organization=instance.organization if instance.overview_public else None,
        contact=instance.contact if instance.overview_public else None,
        setup_complete=instance.setup_complete,
        capabilities=["check", "federation"],
        corpus_version=instance.corpus_version,
        document_count=int(document_count),
        supported_response_languages=list(settings.supported_languages),
        supported_corpus_languages=list(settings.supported_languages),
        languages=list(settings.supported_languages),
        features={
            "fast_mode": True,
            "research_summary": True,
            "vision": settings.vision_enabled,
            "federation": True,
            "direct_index": direct.effective,
        },
        federation=FederationInfo(
            protocol_version=FEDERATION_PROTOCOL_VERSION,
            keys=[
                FederationKeyInfo(
                    kid=row.kid,
                    public_key=row.public_key,
                    created_at=row.created_at,
                    retired_at=row.retired_at,
                )
                for row in key_rows
            ],
        ),
    )
