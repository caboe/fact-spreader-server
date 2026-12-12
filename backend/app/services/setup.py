"""First-run setup wizard (IMPLEMENT Phase 5, PROTOCOL §4.5).

The wizard replaces ``make bootstrap`` as the normal path: a fresh volume starts with no
instance and no users, and nothing that costs a model call runs until setup is complete.
Every step is idempotent-safe: a repeated call updates the same rows, never a second admin.

The wizard is reachable without a session only while no admin exists, and even then it
requires the deployment's ``SETUP_TOKEN``. That keeps a publicly reachable fresh instance
from being claimed by the first visitor (DECISIONS D47).
"""

from __future__ import annotations

import secrets
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

import httpx
import pyotp
from fastapi import Depends
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.api import ModerationInfo, SourceGrade
from app.core.config import Settings
from app.core.errors import AppError
from app.core.http import (
    CircuitOpenError,
    InvalidCompressedResponse,
    ResponseTooLargeError,
    UnsupportedContentEncoding,
)
from app.core.ids import new_id, utcnow
from app.core.security import constant_time_equals, hash_password, validate_password
from app.db.models import (
    AuditLog,
    Instance,
    ModelRecord,
    Provider,
    Setting,
    User,
)
from app.db.session import get_session
from app.llm.aliases import (
    FS_AUDIT,
    FS_CHAT,
    FS_EMBEDDING,
    FS_EXTRACT,
    FS_MODERATION,
    FS_SUMMARY,
    FS_VERIFY,
)
from app.llm.client import LLMClient
from app.services.auth import TOTP_ISSUER, new_recovery_codes
from app.services.capability_probes import probe_embedding_model
from app.services.direct_index import set_enabled as set_direct_index
from app.services.federation.identity import ensure_instance_key
from app.services.gate_policy import set_gate_min_quality
from app.services.moderation import ModerationService
from app.services.providers import (
    box,
    probe_embedding_models,
    probe_provider,
    upsert_model,
    upsert_provider,
)

STEPS: tuple[str, ...] = ("admin", "totp", "organization", "provider", "models", "moderation")
CHAT_ALIASES = (FS_CHAT, FS_EXTRACT, FS_VERIFY, FS_AUDIT, FS_MODERATION, FS_SUMMARY)
SETUP_MODERATION_SAMPLE = "The city council approved the budget on Tuesday."


def _setting_key(name: str) -> str:
    return f"setup.{name}"


async def _read_setting(session: AsyncSession, name: str) -> dict[str, Any] | None:
    row = await session.get(Setting, _setting_key(name))
    return dict(row.value) if row is not None else None


async def _write_setting(
    session: AsyncSession, name: str, value: dict[str, Any], *, now: datetime | None = None
) -> None:
    timestamp = now or utcnow()
    row = await session.get(Setting, _setting_key(name))
    if row is None:
        session.add(Setting(key=_setting_key(name), value=value, updated_at=timestamp))
    else:
        row.value = value
        row.updated_at = timestamp


async def _delete_setting(session: AsyncSession, name: str) -> None:
    """Drop a completed step so the wizard asks for it again after an upstream change."""
    row = await session.get(Setting, _setting_key(name))
    if row is not None:
        await session.delete(row)


async def get_instance(session: AsyncSession) -> Instance | None:
    return (await session.execute(select(Instance).limit(1))).scalar_one_or_none()


async def setup_status_is_private(session: AsyncSession) -> bool:
    """Whether the wizard state has an owner and is therefore administrator-only.

    A fresh volume has no account to sign in with, so the first-run page must read the
    status without a session. That stays true until the first admin has confirmed TOTP.
    From then on - and for an instance completed by ``make bootstrap`` - the wizard state
    is private and ``GET /api/setup/status`` requires ``config:manage`` (D136).
    """
    instance = await get_instance(session)
    if instance is not None and instance.setup_complete:
        return True
    admin = await _read_setting(session, "admin")
    return bool(admin and admin.get("totp_confirmed"))


def _embedding_test_state(value: dict[str, Any] | None) -> dict[str, Any] | None:
    """The public shape of the last embedding test, or ``None`` before one ran."""
    if value is None:
        return None
    dimension = value.get("dimension")
    return {
        "model": str(value.get("model", "")),
        "multilingual": bool(value.get("multilingual", True)),
        "passed": bool(value.get("passed", False)),
        "dimension": int(dimension) if dimension is not None else None,
        "detail": str(value.get("detail", "")),
        "tested_at": str(value.get("tested_at", "")),
    }


async def _provider_public(
    session: AsyncSession, value: dict[str, Any] | None
) -> dict[str, Any] | None:
    """The public state of a tested provider, with whether its key is already stored."""
    state = _provider_state(value)
    if state is None or value is None:
        return state
    row = await session.get(Provider, str(value.get("provider_id", "")))
    state["has_key"] = bool(row is not None and row.api_key_enc)
    return state


def _provider_state(value: dict[str, Any] | None) -> dict[str, Any] | None:
    """The public shape of a tested provider, or ``None`` when that use is open.

    Older settings rows predate the ``models`` key; an empty list keeps them readable and
    lets the UI fall back to free text for those instances.
    """
    if value is None:
        return None
    return {
        "name": str(value.get("name", "")),
        "base_url": str(value.get("base_url", "")),
        "is_local": bool(value.get("is_local", False)),
        "models": [str(model) for model in value.get("models", [])],
    }


async def setup_state(session: AsyncSession, settings: Settings) -> dict[str, Any]:
    instance = await get_instance(session)
    admin = await _read_setting(session, "admin")
    totp_confirmed = bool(admin and admin.get("totp_confirmed"))
    organization = await _read_setting(session, "organization")
    provider = await _read_setting(session, "provider")
    embedding_provider = await _read_setting(session, "provider_embedding")
    models = await _read_setting(session, "models")
    moderation = await _read_setting(session, "moderation")
    embedding_test = await _read_setting(session, "embedding_test")
    complete = bool(instance and instance.setup_complete)
    providers_match_assignment = (
        models is None
        or provider is None
        or embedding_provider is None
        or (
            models.get("provider_id") == provider.get("provider_id")
            and models.get("embedding_provider_id") == embedding_provider.get("provider_id")
        )
    )
    steps = {
        "admin": admin is not None,
        "totp": totp_confirmed,
        "organization": organization is not None,
        # A corpus needs an embedding endpoint of its own: a chat provider that happens to
        # answer /models is not evidence that it can embed. The operator tests each use
        # (the same provider may serve both, tested once per use), so the step stays open
        # until the embedding provider has answered too.
        "provider": provider is not None and embedding_provider is not None,
        # Reopening the assignment after a provider change keeps the aliases from pointing
        # at an endpoint the operator has replaced. Rows written before the embedding
        # provider was recorded have no id to compare and therefore reopen once.
        "models": models is not None and providers_match_assignment,
        "moderation": moderation is not None,
    }
    next_step = next((name for name in STEPS if not steps[name]), None)
    # The organization and models steps are revisitable, so expose what they saved; a
    # stale model assignment (the provider no longer matches) is not offered as a prefill.
    organization_setup = None
    if organization is not None:
        organization_setup = {
            "name": str(organization.get("name", instance.name if instance else "")),
            "organization": organization.get("organization"),
            "contact": organization.get("contact"),
            "overview_public": bool(
                organization.get("overview_public", bool(instance and instance.overview_public))
            ),
            "monthly_budget_usd": organization.get(
                "monthly_budget_usd",
                float(instance.monthly_budget_usd) if instance else None,
            ),
            "gate_min_quality": instance.gate_min_quality if instance else None,
            "direct_index_enabled": bool(instance.direct_index_enabled) if instance else False,
        }
    assigned_models = None
    if steps["models"] and models is not None:
        assigned_models = {
            "chat_model": str(models.get("chat_model", "")),
            "embedding_model": str(models.get("embedding_model", "")),
            "multilingual": bool(models.get("multilingual", True)),
        }
    # The public instance document only publishes organization and contact when the
    # operator opted in. The wizard may show them while setup is still open (the caller
    # has the setup token or config:manage); after completion it follows the same rule.
    reveal_identity = not complete or bool(instance and instance.overview_public)
    return {
        "started": admin is not None,
        "complete": complete,
        "setup_token_required": bool(settings.setup_token.get_secret_value()),
        "steps": steps,
        "next_step": None if complete else next_step,
        "embedding_dim": settings.embedding_dim,
        "chat_provider": await _provider_public(session, provider),
        "embedding_provider": await _provider_public(session, embedding_provider),
        "organization_setup": organization_setup,
        "assigned_models": assigned_models,
        "embedding_test": _embedding_test_state(embedding_test),
        "instance": None
        if instance is None
        else {
            "name": instance.name,
            "organization": instance.organization if reveal_identity else None,
            "contact": instance.contact if reveal_identity else None,
        },
    }


def verify_setup_token(settings: Settings, token: str) -> None:
    expected = settings.setup_token.get_secret_value()
    if not expected:
        raise AppError(
            403,
            "setup_token_not_configured",
            "Set SETUP_TOKEN on the deployment before opening the setup wizard.",
        )
    if not constant_time_equals(expected, token):
        raise AppError(403, "invalid_setup_token", "The setup token is invalid.")


async def require_setup_open(session: AsyncSession) -> Instance | None:
    instance = await get_instance(session)
    if instance is not None and instance.setup_complete:
        raise AppError(409, "setup_complete", "Setup is already complete.")
    return instance


async def create_admin(
    session: AsyncSession,
    settings: Settings,
    *,
    token: str,
    email: str,
    password: str,
    display_name: str,
) -> tuple[User, str]:
    verify_setup_token(settings, token)
    await require_setup_open(session)
    address = email.casefold().strip()
    if "@" not in address or len(address) < 5:
        raise AppError(422, "invalid_email", "Enter a valid email address.")
    validate_password(password, address)
    if (await session.execute(select(exists().where(User.id.isnot(None))))).scalar_one():
        raise AppError(409, "setup_already_started", "An account already exists.")
    now = utcnow()
    instance = await get_instance(session)
    if instance is None:
        instance = Instance(
            id=new_id("inst"),
            name="Fact Spreader",
            organization=None,
            contact=None,
            setup_complete=False,
            overview_public=False,
            corpus_version="sha256:empty",
            monthly_budget_usd=Decimal(str(settings.monthly_budget_usd)),
            created_at=now,
            updated_at=now,
        )
        session.add(instance)
        await session.flush()
    user = User(
        id=new_id("usr"),
        email=address,
        display_name=display_name,
        password_hash=hash_password(password),
        roles=["admin"],
        permissions=[],
        denied_permissions=[],
        requests_per_day=settings.requests_per_day,
        text_chars=settings.user_text_chars,
        max_file_bytes=settings.user_max_file_bytes,
        max_batch_files=settings.user_max_batch_files,
        is_active=True,
        totp_secret_enc=None,
        totp_enabled=False,
        totp_recovery_codes=[],
        llm_budget_usd=Decimal(str(settings.user_budget_usd)),
        created_at=now,
        updated_at=now,
    )
    secret = pyotp.random_base32()
    from app.services.auth import encrypt_totp_secret

    user.totp_secret_enc = encrypt_totp_secret(settings, secret)
    session.add(user)
    await session.flush()
    await _write_setting(
        session,
        "admin",
        {
            "user_id": user.id,
            "email": user.email,
            "created_at": now.isoformat(),
            "totp_confirmed": False,
        },
        now=now,
    )
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=None,
            actor_type="system",
            action="setup_admin_created",
            object_type="user",
            object_id=user.id,
            detail={"email": user.email},
            created_at=now,
        )
    )
    await session.commit()
    return user, secret


def provisioning_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=TOTP_ISSUER)


async def confirm_admin_totp(
    session: AsyncSession, settings: Settings, *, token: str, code: str
) -> list[str]:
    verify_setup_token(settings, token)
    await require_setup_open(session)
    admin = await _read_setting(session, "admin")
    if admin is None:
        raise AppError(409, "setup_step_missing", "Create the administrator account first.")
    user = await session.get(User, str(admin["user_id"]))
    if user is None or user.totp_secret_enc is None:
        raise AppError(409, "setup_step_missing", "Create the administrator account first.")
    from app.services.auth import decrypt_totp_secret

    secret = decrypt_totp_secret(settings, user.totp_secret_enc)
    if not pyotp.TOTP(secret).verify(code.strip(), valid_window=1):
        raise AppError(401, "invalid_totp", "The TOTP code is invalid.")
    plain, hashed = new_recovery_codes()
    user.totp_enabled = True
    user.totp_recovery_codes = hashed
    user.updated_at = utcnow()
    admin["totp_confirmed"] = True
    await _write_setting(session, "admin", admin)
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=user.id,
            actor_type="user",
            action="setup_totp_confirmed",
            object_type="user",
            object_id=user.id,
            detail={},
            created_at=utcnow(),
        )
    )
    await session.commit()
    return plain


async def set_organization(
    session: AsyncSession,
    settings: Settings,
    *,
    name: str,
    organization: str | None,
    contact: str | None,
    overview_public: bool,
    monthly_budget_usd: float | None,
    gate_min_quality: SourceGrade | None = None,
    direct_index_enabled: bool | None = None,
) -> None:
    await require_setup_open(session)
    admin = await _read_setting(session, "admin")
    if admin is None:
        raise AppError(409, "setup_step_missing", "Create the administrator account first.")
    if monthly_budget_usd is not None and monthly_budget_usd <= 0:
        raise AppError(422, "invalid_budget", "The monthly budget must be positive.")
    instance = await get_instance(session)
    assert instance is not None  # the admin step creates it
    instance.name = name
    instance.organization = organization
    instance.contact = contact
    instance.overview_public = overview_public
    if monthly_budget_usd is not None:
        instance.monthly_budget_usd = Decimal(str(monthly_budget_usd))
    instance.updated_at = utcnow()
    await _write_setting(
        session,
        "organization",
        {
            "name": name,
            "organization": organization,
            "contact": contact,
            "overview_public": overview_public,
            "monthly_budget_usd": monthly_budget_usd,
        },
    )
    if gate_min_quality is not None:
        # The no-op rule in the service means revisiting the step with the same choice
        # writes no second audit row (PROTOCOL §2.5, D145).
        await set_gate_min_quality(
            session,
            grade=gate_min_quality,
            note="first-run setup",
            actor_id=str(admin.get("user_id") or "") or None,
        )
    if direct_index_enabled is not None:
        # The no-op rule makes revisiting the step with the same choice write no second
        # audit row (PROTOCOL §8.5, D155). The environment four-eyes default can suspend
        # the new mode, which the response reports as effective = false.
        await set_direct_index(
            session,
            settings,
            enabled=direct_index_enabled,
            note="first-run setup",
            actor_id=str(admin.get("user_id") or "") or None,
        )
    await session.commit()


async def configure_provider(
    session: AsyncSession,
    settings: Settings,
    *,
    name: str,
    base_url: str,
    api_key: str | None,
    is_local: bool,
    use: str = "chat",
) -> tuple[Provider, list[str]]:
    await require_setup_open(session)
    if not base_url.startswith(("http://", "https://")):
        raise AppError(422, "invalid_provider_url", "The provider URL must be HTTP(S).")
    supplied_key = api_key
    if not is_local and not api_key:
        # A test without a new key reuses the stored one, but only for the same origin: a
        # key is never carried to a new URL (registry rule, finding M6).
        stored = (
            await session.execute(select(Provider).where(Provider.name == name))
        ).scalar_one_or_none()
        if stored is not None and stored.api_key_enc and stored.base_url == base_url.rstrip("/"):
            api_key = box(settings).decrypt(stored.api_key_enc)
        else:
            raise AppError(422, "provider_key_required", "An external provider needs an API key.")
    if use == "chat":
        models = await probe_provider(base_url, api_key)
    else:
        # The credential and reachability check is the same GET /models as for chat. The
        # suggestions come from the embedding listing only: a chat model must never be
        # offered as an embedding model (D139).
        await probe_provider(base_url, api_key)
        models = await probe_embedding_models(base_url, api_key)
    provider = await upsert_provider(
        session,
        settings,
        name=name,
        base_url=base_url,
        api_key=supplied_key,
        is_local=is_local,
    )
    # A provider test can replace the endpoint or credentials behind the aliases. Any
    # model assignment made against the previous state, and the moderation test that used
    # its chat model, is now stale: reopen both steps. The initial flow tests both uses
    # before it assigns models, so this clears nothing there.
    await _delete_setting(session, "models")
    await _delete_setting(session, "moderation")
    if use == "embedding":
        # A new embedding endpoint invalidates every model test made against the old one.
        await _delete_setting(session, "embedding_test")
    key = "provider" if use == "chat" else "provider_embedding"
    await _write_setting(
        session,
        key,
        {
            "provider_id": provider.id,
            "name": name,
            "base_url": provider.base_url,
            "is_local": is_local,
            "model_count": len(models),
            # Persist the ids so the models step can offer them after a reload; the
            # provider already answered, so a second probe would be a redundant call.
            "models": models,
            "tested_at": utcnow().isoformat(),
        },
    )
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=None,
            actor_type="system",
            action="setup_provider_tested",
            object_type="provider",
            object_id=provider.id,
            detail={"name": name, "base_url": provider.base_url, "models": len(models)},
            created_at=utcnow(),
        )
    )
    await session.commit()
    return provider, models


def embedding_test_verdict(
    status: str, detail: str, dimension: int | None, expected_dimension: int
) -> tuple[bool, str]:
    """Whether a probe proves that the model can fill the corpus (pure over plain data).

    A provider error, a malformed vector or a vector of another length fails the test; the
    detail names the reason so the operator can correct the model id or the endpoint.
    """
    if status != "tested":
        return False, detail
    if dimension != expected_dimension:
        return False, f"dimension_mismatch:{dimension}:expected:{expected_dimension}"
    return True, detail


async def run_embedding_test(
    session: AsyncSession,
    settings: Settings,
    *,
    model: str,
    multilingual: bool,
    transport: Any = None,
) -> dict[str, Any]:
    """Probe the embedding endpoint with ``model`` and store the verdict.

    The probe sends two synthetic sentences, never corpus or user content (see
    ``capability_probes``). An unreachable endpoint counts as a failed test rather than an
    error, so the operator sees why the model is refused.
    """
    await require_setup_open(session)
    embedding_state = await _read_setting(session, "provider_embedding")
    if embedding_state is None:
        raise AppError(
            409, "setup_step_missing", "Test the embedding provider before testing a model."
        )
    provider = await session.get(Provider, str(embedding_state["provider_id"]))
    if provider is None:
        raise AppError(409, "setup_step_missing", "Test the embedding provider again.")
    try:
        probe = await probe_embedding_model(
            provider, model, settings, multilingual=multilingual, transport=transport
        )
        status, detail, dimension = probe.status, probe.detail, probe.dimension
    except (
        httpx.HTTPError,
        CircuitOpenError,
        ResponseTooLargeError,
        UnsupportedContentEncoding,
        InvalidCompressedResponse,
    ):
        status, detail, dimension = "failed", "provider_unreachable", None
    passed, detail = embedding_test_verdict(status, detail, dimension, settings.embedding_dim)
    now = utcnow()
    record: dict[str, Any] = {
        "provider_id": provider.id,
        "model": model,
        "multilingual": multilingual,
        "passed": passed,
        "dimension": dimension,
        "detail": detail[:300],
        "tested_at": now.isoformat(),
    }
    await _write_setting(session, "embedding_test", record, now=now)
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=None,
            actor_type="system",
            action="setup_embedding_tested",
            object_type="provider",
            object_id=provider.id,
            detail={"model": model, "passed": passed, "dimension": dimension},
            created_at=now,
        )
    )
    await session.commit()
    return record


async def assign_models(
    session: AsyncSession,
    settings: Settings,
    *,
    chat_model: str,
    embedding_model: str,
    embedding_dim: int | None,
    multilingual: bool,
) -> list[ModelRecord]:
    await require_setup_open(session)
    provider_state = await _read_setting(session, "provider")
    if provider_state is None:
        raise AppError(409, "setup_step_missing", "Test a provider before assigning models.")
    provider = await session.get(Provider, str(provider_state["provider_id"]))
    if provider is None:
        raise AppError(409, "setup_step_missing", "Test a provider before assigning models.")
    embedding_state = await _read_setting(session, "provider_embedding")
    if embedding_state is None:
        raise AppError(
            409,
            "setup_step_missing",
            "Test the embedding provider (use 'embedding') before assigning models.",
        )
    embedding_provider = await session.get(Provider, str(embedding_state["provider_id"]))
    if embedding_provider is None:
        raise AppError(409, "setup_step_missing", "Test the embedding provider again.")
    if embedding_dim is not None and embedding_dim != settings.embedding_dim:
        raise AppError(
            422,
            "embedding_dim_mismatch",
            f"The corpus embedding dimension is {settings.embedding_dim}.",
        )
    # The model is accepted only with a passing test for this exact id, provider and
    # multilingual setting (D139). A chat model that answers the list is not evidence.
    stored_test = await _read_setting(session, "embedding_test")
    if (
        stored_test is None
        or not stored_test.get("passed")
        or stored_test.get("provider_id") != embedding_provider.id
        or stored_test.get("model") != embedding_model
        or bool(stored_test.get("multilingual")) != multilingual
    ):
        raise AppError(
            409,
            "embedding_not_tested",
            "Test this embedding model with the current settings before saving it.",
        )
    models: list[ModelRecord] = []
    for alias in CHAT_ALIASES:
        models.append(
            await upsert_model(
                session,
                provider=provider,
                alias=alias,
                model_name=chat_model,
                capabilities=["chat", "structured_output"],
                context_window=128_000,
                embedding_dim=None,
                multilingual=multilingual,
                is_local=provider.is_local,
                input_cost=Decimal(str(settings.llm_input_cost_per_mtok)),
                output_cost=Decimal(str(settings.llm_output_cost_per_mtok)),
            )
        )
    models.append(
        await upsert_model(
            session,
            provider=embedding_provider,
            alias=FS_EMBEDDING,
            model_name=embedding_model,
            capabilities=["embedding"],
            context_window=8192,
            embedding_dim=settings.embedding_dim,
            multilingual=True,
            is_local=embedding_provider.is_local,
            input_cost=Decimal("0"),
            output_cost=Decimal("0"),
        )
    )
    # The moderation test runs the chat classifier. Re-assigning models - even the same
    # names, in case the operator corrected the endpoint - makes that result stale.
    await _delete_setting(session, "moderation")
    await _write_setting(
        session,
        "models",
        {
            "provider_id": provider.id,
            "embedding_provider_id": embedding_provider.id,
            "chat_model": chat_model,
            "embedding_model": embedding_model,
            "multilingual": multilingual,
            "aliases": [*CHAT_ALIASES, FS_EMBEDDING],
            "assigned_at": utcnow().isoformat(),
        },
    )
    allow_external = not provider.is_local or not embedding_provider.is_local
    for name, value in (
        ("data_flow.allow_external", {"allow": allow_external}),
        ("moderation.backend", {"alias": FS_MODERATION}),
    ):
        row = await session.get(Setting, name)
        if row is None:
            session.add(Setting(key=name, value=value, updated_at=utcnow()))
        else:
            row.value = value
            row.updated_at = utcnow()
    await session.commit()
    return models


async def _moderation_result(settings: Settings) -> ModerationInfo:
    service = ModerationService(LLMClient(settings, consumer="setup"))
    return await service.classify_check(SETUP_MODERATION_SAMPLE, user_id=None)


async def run_moderation_test(session: AsyncSession, settings: Settings) -> ModerationInfo:
    await require_setup_open(session)
    models_state = await _read_setting(session, "models")
    if models_state is None:
        raise AppError(409, "setup_step_missing", "Assign models before testing moderation.")
    result = await _moderation_result(settings)
    if result.flagged:
        raise AppError(
            422,
            "moderation_test_failed",
            "The classifier flagged the benign sample; its configuration is not usable.",
        )
    await _write_setting(
        session,
        "moderation",
        {
            "backend": result.backend,
            "flagged": False,
            "tested_at": utcnow().isoformat(),
        },
    )
    await session.commit()
    return result


def _missing_steps(state: dict[str, Any]) -> list[str]:
    steps = state["steps"]
    return [name for name in STEPS if not steps[name]]


async def complete_setup(session: AsyncSession, settings: Settings) -> Instance:
    instance = await require_setup_open(session)
    state = await setup_state(session, settings)
    missing = _missing_steps(state)
    if missing:
        raise AppError(
            409,
            "setup_step_missing",
            "Finish these setup steps first: " + ", ".join(missing),
        )
    assert instance is not None
    now = utcnow()
    instance.setup_complete = True
    instance.updated_at = now
    await ensure_instance_key(session, settings)
    await _write_setting(session, "completed", {"completed_at": now.isoformat()}, now=now)
    session.add(
        AuditLog(
            id=new_id("aud"),
            actor_id=None,
            actor_type="system",
            action="setup_completed",
            object_type="instance",
            object_id=instance.id,
            detail={"steps": list(STEPS)},
            created_at=now,
        )
    )
    await session.commit()
    return instance


async def setup_gate(session: AsyncSession) -> None:
    """Refuse until setup is complete (IMPLEMENT Phase 5)."""
    instance = await get_instance(session)
    if instance is None or not instance.setup_complete:
        raise AppError(
            503,
            "setup_required",
            "The instance is not set up yet; complete the setup wizard first.",
        )


async def setup_gate_dependency(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    await setup_gate(session)


def new_setup_token() -> str:
    """A token for .env.example and tests; never stored in the database."""
    return secrets.token_urlsafe(24)
