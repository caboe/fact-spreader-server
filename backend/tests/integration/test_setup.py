"""First-run setup wizard: token, order, gate, TOTP and completion (IMPLEMENT Phase 5)."""

from __future__ import annotations

from typing import Any

import httpx
import pyotp
import pytest
from app.contracts.api import ModerationInfo
from app.core.errors import AppError
from app.core.ids import new_id, utcnow
from app.core.security import hash_password
from app.db.models import (
    ApiKey,
    AuditLog,
    DeviceToken,
    Instance,
    SessionToken,
    Setting,
    User,
)
from app.services.capability_probes import ProbeResult
from app.services.setup import setup_gate
from pydantic import SecretStr
from sqlalchemy import delete, select

pytestmark = pytest.mark.integration

ADMIN_EMAIL = "setup@test.invalid"
ADMIN_PASSWORD = "correct-horse-battery-9"
SETUP_TOKEN = "test-setup-token"


async def _empty_database(app: Any) -> None:
    async with app.state.db.session_factory() as session:
        for model in (SessionToken, ApiKey, DeviceToken, User, Instance, Setting):
            await session.execute(delete(model))
        await session.commit()


async def _login(client: httpx.AsyncClient, email: str, password: str, code: str | None) -> Any:
    payload = {"email": email, "password": password}
    if code is not None:
        payload["totp_code"] = code
    return await client.post("/api/auth/login", json=payload)


@pytest.mark.asyncio
async def test_fresh_instance_completes_the_wizard_in_order_and_blocks_checks(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _empty_database(app)

    async def fake_probe(base_url: str, api_key: str | None) -> list[str]:
        return ["deepseek-chat", "bge-m3"]

    async def fake_moderation(settings: Any) -> ModerationInfo:
        return ModerationInfo(backend="llm_classifier:fs-moderation")

    async def fake_embedding_listing(base_url: str, api_key: str | None) -> list[str]:
        # The embedding suggestions come from the embedding listing, never from /models.
        return ["bge-m3"]

    async def fake_embedding_probe(
        provider: Any,
        model_name: str,
        settings: Any,
        *,
        multilingual: bool = True,
        transport: Any = None,
    ) -> ProbeResult:
        # "wrong-dim" answers with a vector of another length than EMBEDDING_DIM.
        dimension = 768 if model_name == "wrong-dim" else 1024
        return ProbeResult("embedding", "tested", f"dimension:{dimension}", dimension)

    monkeypatch.setattr("app.services.setup.probe_provider", fake_probe)
    monkeypatch.setattr("app.services.setup.probe_embedding_models", fake_embedding_listing)
    monkeypatch.setattr("app.services.setup.probe_embedding_model", fake_embedding_probe)
    monkeypatch.setattr("app.services.setup._moderation_result", fake_moderation)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as public:
        status = await public.get("/api/setup/status")
        assert status.status_code == 200
        body = status.json()
        assert body["complete"] is False
        assert body["started"] is False
        assert body["next_step"] == "admin"
        assert body["steps"] == {
            "admin": False,
            "totp": False,
            "organization": False,
            "provider": False,
            "models": False,
            "moderation": False,
        }

        bad_token = await public.post(
            "/api/setup/admin",
            json={
                "token": "wrong-token",
                "email": ADMIN_EMAIL,
                "password": ADMIN_PASSWORD,
                "display_name": "Operator",
            },
        )
        assert bad_token.status_code == 403
        assert bad_token.json()["code"] == "invalid_setup_token"

        weak = await public.post(
            "/api/setup/admin",
            json={
                "token": SETUP_TOKEN,
                "email": ADMIN_EMAIL,
                "password": "short",
                "display_name": "Operator",
            },
        )
        assert weak.status_code == 422
        assert weak.json()["code"] == "weak_password"

        created = await public.post(
            "/api/setup/admin",
            json={
                "token": SETUP_TOKEN,
                "email": ADMIN_EMAIL,
                "password": ADMIN_PASSWORD,
                "display_name": "Operator",
            },
        )
        assert created.status_code == 201, created.text
        secret = created.json()["totp_secret"]
        assert created.json()["provisioning_uri"].startswith("otpauth://totp/")

        # The first-run page must still read the status before the admin can sign in.
        assert (await public.get("/api/setup/status")).status_code == 200

        duplicate = await public.post(
            "/api/setup/admin",
            json={
                "token": SETUP_TOKEN,
                "email": "second@test.invalid",
                "password": ADMIN_PASSWORD,
                "display_name": "Second",
            },
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["code"] == "setup_already_started"

        pre_enrolment = await _login(public, ADMIN_EMAIL, ADMIN_PASSWORD, None)
        assert pre_enrolment.status_code == 200
        assert pre_enrolment.json()["totp_setup_required"] is True
        assert "config:manage" not in pre_enrolment.json()["user"]["permissions"]

        wrong_code = await public.post(
            "/api/setup/admin/totp", json={"token": SETUP_TOKEN, "code": "000000"}
        )
        assert wrong_code.status_code == 401
        confirmed = await public.post(
            "/api/setup/admin/totp",
            json={"token": SETUP_TOKEN, "code": pyotp.TOTP(secret).now()},
        )
        assert confirmed.status_code == 200, confirmed.text
        assert len(confirmed.json()["recovery_codes"]) == 8

        # With TOTP confirmed the admin can sign in; the wizard state is now private.
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as anonymous:
            hidden = await anonymous.get("/api/setup/status")
            assert hidden.status_code == 401
            assert hidden.json()["code"] == "authentication_required"

        login = await _login(public, ADMIN_EMAIL, ADMIN_PASSWORD, pyotp.TOTP(secret).now())
        assert login.status_code == 200, login.text
        assert login.json()["totp_setup_required"] is False
        csrf = login.json()["csrf_token"]
        headers = {"X-CSRF-Token": csrf}

        # The instance is still incomplete: no check, chat or research may start.
        blocked = await public.post("/v1/search", json={"query": "budget"}, headers=headers)
        assert blocked.status_code == 503
        assert blocked.json()["code"] == "setup_required"

        # Documents are gated too (D140): no submission and no approval before the setup, so
        # no indexing can start that needs the embedding alias. The gate runs before the
        # route, so a document that does not exist still answers 503, not 404.
        blocked_submit = await public.post("/v1/documents", headers=headers, json={})
        assert blocked_submit.status_code == 503, blocked_submit.text
        assert blocked_submit.json()["code"] == "setup_required"
        blocked_approve = await public.post(
            "/v1/documents/doc_missing/approve", headers=headers, json={}
        )
        assert blocked_approve.status_code == 503, blocked_approve.text
        assert blocked_approve.json()["code"] == "setup_required"
        async with app.state.db.session_factory() as session:
            with pytest.raises(AppError) as raised:
                await setup_gate(session)
            assert raised.value.code == "setup_required"

        premature = await public.post("/api/setup/complete", headers=headers)
        assert premature.status_code == 409
        assert premature.json()["code"] == "setup_step_missing"

        organization = await public.post(
            "/api/setup/organization",
            headers=headers,
            json={"name": "Fact Spreader Test", "organization": "Test Org"},
        )
        assert organization.status_code == 200, organization.text
        assert organization.json()["steps"]["organization"] is True
        organization_state = organization.json()["organization_setup"]
        assert organization_state["name"] == "Fact Spreader Test"
        assert organization_state["organization"] == "Test Org"
        assert organization_state["overview_public"] is False

        provider = await public.post(
            "/api/setup/provider",
            headers=headers,
            json={
                "name": "local-llm",
                "base_url": "http://127.0.0.1:11434/v1",
                "is_local": True,
            },
        )
        assert provider.status_code == 200, provider.text
        assert "deepseek-chat" in provider.json()["models"]

        # The chat endpoint answered, but a corpus also embeds: the step stays open and
        # the wizard exposes the ids it found so the models step can offer them after a
        # reload instead of asking the operator to retype them from memory.
        after_chat = (await public.get("/api/setup/status")).json()
        assert after_chat["steps"]["provider"] is False
        assert after_chat["chat_provider"]["name"] == "local-llm"
        assert after_chat["chat_provider"]["models"] == ["deepseek-chat", "bge-m3"]
        assert after_chat["embedding_provider"] is None
        assert after_chat["embedding_dim"] == app.state.settings.embedding_dim

        # Without an embedding endpoint the assignment would silently point embeddings at
        # the chat provider, which cannot embed. Refuse instead.
        missing_embedding = await public.post(
            "/api/setup/models",
            headers=headers,
            json={"chat_model": "deepseek-chat", "embedding_model": "bge-m3"},
        )
        assert missing_embedding.status_code == 409
        assert missing_embedding.json()["code"] == "setup_step_missing"

        embedding_provider = await public.post(
            "/api/setup/provider",
            headers=headers,
            json={
                "name": "local-embeddings",
                "base_url": "http://127.0.0.1:11434/v1",
                "is_local": True,
                "use": "embedding",
            },
        )
        assert embedding_provider.status_code == 200, embedding_provider.text

        after_embedding = (await public.get("/api/setup/status")).json()
        assert after_embedding["steps"]["provider"] is True
        assert after_embedding["embedding_provider"]["name"] == "local-embeddings"
        assert after_embedding["embedding_provider"]["models"] == ["bge-m3"]

        # An embedding model is refused until a test for this exact id passed (D139).
        untested = await public.post(
            "/api/setup/models",
            headers=headers,
            json={"chat_model": "deepseek-chat", "embedding_model": "bge-m3"},
        )
        assert untested.status_code == 409
        assert untested.json()["code"] == "embedding_not_tested"

        wrong = await public.post(
            "/api/setup/embedding-test",
            headers=headers,
            json={"model": "wrong-dim", "multilingual": True},
        )
        assert wrong.status_code == 200, wrong.text
        assert wrong.json()["passed"] is False
        assert wrong.json()["detail"] == "dimension_mismatch:768:expected:1024"
        refused = await public.post(
            "/api/setup/models",
            headers=headers,
            json={"chat_model": "deepseek-chat", "embedding_model": "wrong-dim"},
        )
        assert refused.status_code == 409
        assert refused.json()["code"] == "embedding_not_tested"

        tested = await public.post(
            "/api/setup/embedding-test",
            headers=headers,
            json={"model": "bge-m3", "multilingual": True},
        )
        assert tested.status_code == 200, tested.text
        assert tested.json()["passed"] is True
        assert tested.json()["dimension"] == 1024
        assert (await public.get("/api/setup/status")).json()["embedding_test"]["passed"] is True

        models = await public.post(
            "/api/setup/models",
            headers=headers,
            json={
                "chat_model": "deepseek-chat",
                "embedding_model": "bge-m3",
                "embedding_dim": 1024,
            },
        )
        assert models.status_code == 200, models.text
        assert "fs-embedding" in models.json()["aliases"]

        after_models = (await public.get("/api/setup/status")).json()
        assert after_models["assigned_models"] == {
            "chat_model": "deepseek-chat",
            "embedding_model": "bge-m3",
            "multilingual": True,
        }
        assert after_models["next_step"] == "moderation"

        moderation = await public.post("/api/setup/moderation-test", headers=headers)
        assert moderation.status_code == 200, moderation.text
        assert moderation.json()["flagged"] is False

        # Re-saving the assignment makes the moderation result stale, and testing a
        # provider invalidates the assignment in turn. Both steps must reopen so an
        # operator can correct a mistaken model without a hidden API call.
        resaved = await public.post(
            "/api/setup/models",
            headers=headers,
            json={
                "chat_model": "deepseek-chat",
                "embedding_model": "bge-m3",
                "embedding_dim": 1024,
            },
        )
        assert resaved.status_code == 200, resaved.text
        reopened = (await public.get("/api/setup/status")).json()
        assert reopened["steps"]["models"] is True
        assert reopened["steps"]["moderation"] is False
        assert reopened["next_step"] == "moderation"

        retested = await public.post(
            "/api/setup/provider",
            headers=headers,
            json={
                "name": "local-llm",
                "base_url": "http://127.0.0.1:11434/v1",
                "is_local": True,
            },
        )
        assert retested.status_code == 200, retested.text
        invalidated = (await public.get("/api/setup/status")).json()
        assert invalidated["steps"]["provider"] is True
        assert invalidated["steps"]["models"] is False
        assert invalidated["steps"]["moderation"] is False
        assert invalidated["assigned_models"] is None
        assert invalidated["next_step"] == "models"

        final_models = await public.post(
            "/api/setup/models",
            headers=headers,
            json={
                "chat_model": "deepseek-chat",
                "embedding_model": "bge-m3",
                "embedding_dim": 1024,
            },
        )
        assert final_models.status_code == 200, final_models.text
        final_moderation = await public.post("/api/setup/moderation-test", headers=headers)
        assert final_moderation.status_code == 200, final_moderation.text

        final_status = await public.get("/api/setup/status")
        assert final_status.json()["steps"] == {step: True for step in final_status.json()["steps"]}
        assert final_status.json()["next_step"] is None

        completed = await public.post("/api/setup/complete", headers=headers)
        assert completed.status_code == 200, completed.text
        assert completed.json()["complete"] is True

        # A completed wizard stays administrator-only for anonymous callers.
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as anonymous:
            assert (await anonymous.get("/api/setup/status")).status_code == 401

        instance = await public.get("/v1/instance")
        assert instance.status_code == 200
        assert instance.json()["setup_complete"] is True


@pytest.mark.asyncio
async def test_setup_status_is_administrator_only_for_a_signed_in_non_admin(app: Any) -> None:
    """Prevents regression: a normal user must not read the wizard state (D136)."""
    email = "reader@test.invalid"
    password = "correct-horse-battery-9"
    async with app.state.db.session_factory() as session:
        session.add(
            User(
                id=new_id("usr"),
                email=email,
                display_name="Reader",
                password_hash=hash_password(password),
                roles=[],
                permissions=[],
                denied_permissions=[],
                is_active=True,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        await session.commit()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login = await _login(client, email, password, None)
        assert login.status_code == 200, login.text
        denied = await client.get("/api/setup/status")
        assert denied.status_code == 403
        assert denied.json()["code"] == "permission_denied"


@pytest.mark.asyncio
async def test_setup_wizard_cannot_run_without_a_configured_token(app: Any) -> None:
    await _empty_database(app)
    app.state.settings.setup_token = SecretStr("")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as public:
        status = await public.get("/api/setup/status")
        assert status.json()["setup_token_required"] is False
        blocked = await public.post(
            "/api/setup/admin",
            json={
                "token": "anything",
                "email": ADMIN_EMAIL,
                "password": ADMIN_PASSWORD,
                "display_name": "Operator",
            },
        )
        assert blocked.status_code == 403
        assert blocked.json()["code"] == "setup_token_not_configured"


@pytest.mark.asyncio
async def test_provider_test_reuses_the_stored_key_only_for_the_same_origin(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prevents regression: going back to the provider step forced the key to be retyped.

    A test without a new key reuses the stored key for the same provider name and origin.
    A new origin still needs a key, so a stored key is never carried to another URL (M6).
    """
    from app.services import setup as wizard

    await _empty_database(app)
    seen: list[str | None] = []

    async def fake_probe(base_url: str, api_key: str | None, **_: Any) -> list[str]:
        seen.append(api_key)
        return ["deepseek-chat"]

    monkeypatch.setattr("app.services.setup.probe_provider", fake_probe)
    settings = app.state.settings
    async with app.state.db.session_factory() as session:
        await wizard.create_admin(
            session,
            settings,
            token=SETUP_TOKEN,
            email=ADMIN_EMAIL,
            password=ADMIN_PASSWORD,
            display_name="Operator",
        )
        await wizard.configure_provider(
            session,
            settings,
            name="chat",
            base_url="https://api.example.test/v1",
            api_key="sk-first",
            is_local=False,
            use="chat",
        )
        await wizard.configure_provider(
            session,
            settings,
            name="chat",
            base_url="https://api.example.test/v1",
            api_key=None,
            is_local=False,
            use="chat",
        )
        assert seen == ["sk-first", "sk-first"]

        with pytest.raises(AppError) as raised:
            await wizard.configure_provider(
                session,
                settings,
                name="chat",
                base_url="https://elsewhere.example.test/v1",
                api_key=None,
                is_local=False,
                use="chat",
            )
        assert raised.value.code == "provider_key_required"
        assert seen == ["sk-first", "sk-first"]

        state = await wizard.setup_state(session, settings)
        assert state["chat_provider"]["has_key"] is True
        assert "sk-first" not in str(state)


@pytest.mark.asyncio
async def test_the_organization_step_sets_the_gate_minimum_once_and_prefills_it(
    app: Any,
) -> None:
    await _empty_database(app)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as public:
        created = await public.post(
            "/api/setup/admin",
            json={
                "token": SETUP_TOKEN,
                "email": ADMIN_EMAIL,
                "password": ADMIN_PASSWORD,
                "display_name": "Operator",
            },
        )
        assert created.status_code == 201, created.text
        secret = created.json()["totp_secret"]
        confirmed = await public.post(
            "/api/setup/admin/totp",
            json={"token": SETUP_TOKEN, "code": pyotp.TOTP(secret).now()},
        )
        assert confirmed.status_code == 200, confirmed.text
        login = await _login(public, ADMIN_EMAIL, ADMIN_PASSWORD, pyotp.TOTP(secret).now())
        assert login.status_code == 200, login.text
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}

        # Omitting the field leaves the stored value NULL (the default B) and audits nothing.
        omitted = await public.post(
            "/api/setup/organization",
            headers=headers,
            json={"name": "Fact Spreader Test"},
        )
        assert omitted.status_code == 200, omitted.text
        async with app.state.db.session_factory() as session:
            instance = (await session.execute(select(Instance).limit(1))).scalar_one()
            assert instance.gate_min_quality is None
            audits = list(
                (
                    await session.execute(
                        select(AuditLog).where(AuditLog.action == "gate_min_quality_changed")
                    )
                ).scalars()
            )
            admin_id = str(
                (
                    await session.execute(select(User.id).where(User.email == ADMIN_EMAIL))
                ).scalar_one()
            )
        assert audits == []
        fresh_gate = await public.get("/v1/config/gate")
        assert fresh_gate.json()["min_quality"] == "B"
        assert fresh_gate.json()["updated_at"] is None

        saved = await public.post(
            "/api/setup/organization",
            headers=headers,
            json={"name": "Fact Spreader Test", "gate_min_quality": "D"},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["organization_setup"]["gate_min_quality"] == "D"
        async with app.state.db.session_factory() as session:
            instance = (await session.execute(select(Instance).limit(1))).scalar_one()
            audits = list(
                (
                    await session.execute(
                        select(AuditLog).where(AuditLog.action == "gate_min_quality_changed")
                    )
                ).scalars()
            )
        assert instance.gate_min_quality == "D"
        assert len(audits) == 1
        assert audits[0].detail == {
            "min_quality": "D",
            "previous_min_quality": "B",
            "note": "first-run setup",
        }
        assert audits[0].actor_id == admin_id

        status = await public.get("/api/setup/status")
        assert status.status_code == 200, status.text
        assert status.json()["organization_setup"]["gate_min_quality"] == "D"
        gate = await public.get("/v1/config/gate")
        assert gate.json()["min_quality"] == "D"
        assert gate.json()["updated_by"] == admin_id

        # Re-saving the step with the same choice is a no-op: no second audit row.
        again = await public.post(
            "/api/setup/organization",
            headers=headers,
            json={"name": "Fact Spreader Test", "gate_min_quality": "D"},
        )
        assert again.status_code == 200, again.text
        assert again.json()["organization_setup"]["gate_min_quality"] == "D"
        async with app.state.db.session_factory() as session:
            audits = list(
                (
                    await session.execute(
                        select(AuditLog).where(AuditLog.action == "gate_min_quality_changed")
                    )
                ).scalars()
            )
        assert len(audits) == 1

        invalid = await public.post(
            "/api/setup/organization",
            headers=headers,
            json={"name": "Fact Spreader Test", "gate_min_quality": "E"},
        )
        assert invalid.status_code == 422
        async with app.state.db.session_factory() as session:
            audits = list(
                (
                    await session.execute(
                        select(AuditLog).where(AuditLog.action == "gate_min_quality_changed")
                    )
                ).scalars()
            )
        assert len(audits) == 1


@pytest.mark.asyncio
async def test_the_organization_step_sets_direct_index_once_and_prefills_it(app: Any) -> None:
    await _empty_database(app)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as public:
        created = await public.post(
            "/api/setup/admin",
            json={
                "token": SETUP_TOKEN,
                "email": ADMIN_EMAIL,
                "password": ADMIN_PASSWORD,
                "display_name": "Operator",
            },
        )
        assert created.status_code == 201, created.text
        secret = created.json()["totp_secret"]
        confirmed = await public.post(
            "/api/setup/admin/totp",
            json={"token": SETUP_TOKEN, "code": pyotp.TOTP(secret).now()},
        )
        assert confirmed.status_code == 200, confirmed.text
        login = await _login(public, ADMIN_EMAIL, ADMIN_PASSWORD, pyotp.TOTP(secret).now())
        assert login.status_code == 200, login.text
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}

        # Omitting the field keeps the mode off and audits nothing.
        omitted = await public.post(
            "/api/setup/organization",
            headers=headers,
            json={"name": "Fact Spreader Test"},
        )
        assert omitted.status_code == 200, omitted.text
        assert omitted.json()["organization_setup"]["direct_index_enabled"] is False
        async with app.state.db.session_factory() as session:
            instance = (await session.execute(select(Instance).limit(1))).scalar_one()
            admin_id = str(
                (
                    await session.execute(select(User.id).where(User.email == ADMIN_EMAIL))
                ).scalar_one()
            )
            audits = list(
                (
                    await session.execute(
                        select(AuditLog).where(AuditLog.action == "direct_index_changed")
                    )
                ).scalars()
            )
        assert instance.direct_index_enabled is False
        assert audits == []

        saved = await public.post(
            "/api/setup/organization",
            headers=headers,
            json={"name": "Fact Spreader Test", "direct_index_enabled": True},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["organization_setup"]["direct_index_enabled"] is True
        async with app.state.db.session_factory() as session:
            instance = (await session.execute(select(Instance).limit(1))).scalar_one()
            audits = list(
                (
                    await session.execute(
                        select(AuditLog).where(AuditLog.action == "direct_index_changed")
                    )
                ).scalars()
            )
        assert instance.direct_index_enabled is True
        assert len(audits) == 1
        assert audits[0].detail == {
            "enabled": True,
            "previous_enabled": False,
            "effective_after": True,
            "suspended_reason": None,
            "note": "first-run setup",
        }
        assert audits[0].actor_id == admin_id

        status = await public.get("/api/setup/status")
        assert status.status_code == 200, status.text
        assert status.json()["organization_setup"]["direct_index_enabled"] is True
        policy = await public.get("/v1/config/direct-index")
        assert policy.json()["enabled"] is True
        assert policy.json()["updated_by"] == admin_id

        # Re-saving the step with the same choice is a no-op: no second audit row.
        again = await public.post(
            "/api/setup/organization",
            headers=headers,
            json={"name": "Fact Spreader Test", "direct_index_enabled": True},
        )
        assert again.status_code == 200, again.text
        async with app.state.db.session_factory() as session:
            audits = list(
                (
                    await session.execute(
                        select(AuditLog).where(AuditLog.action == "direct_index_changed")
                    )
                ).scalars()
            )
        assert len(audits) == 1
