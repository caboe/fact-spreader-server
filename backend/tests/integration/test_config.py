"""Provider/model registry, capability tests, role validation and data flow (Phase 6)."""

from __future__ import annotations

from typing import Any, ClassVar

import httpx
import pytest
from app.api.internal import llm as gateway
from app.db.models import Provider, UsageEvent
from app.services.capability_probes import ProbeResult
from app.services.providers import box
from sqlalchemy import select

pytestmark = pytest.mark.integration


async def _fake_probe(
    capability: str,
    provider: Any,
    model: Any,
    settings: Any,
    *,
    transport: Any = None,
) -> ProbeResult:
    return ProbeResult(
        capability,
        "tested",
        "fake_probe",
        1024 if capability == "embedding" else None,
        1,
    )


async def _provider(client: httpx.AsyncClient, name: str, *, is_local: bool = False) -> Any:
    response = await client.post(
        "/v1/config/providers",
        json={
            "name": name,
            "base_url": "http://local.example.invalid/v1"
            if is_local
            else "https://api.example.invalid/v1",
            "api_key": None if is_local else "sk-secret-value",
            "is_local": is_local,
            "test_connection": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["provider"]


async def _model(client: httpx.AsyncClient, provider_id: str, name: str) -> Any:
    response = await client.post(
        "/v1/config/models",
        json={
            "provider_id": provider_id,
            "model_name": name,
            "capabilities": ["chat", "structured_output"],
            "context_window": 16000,
            "multilingual": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_provider_keys_stay_encrypted_and_role_assignment_uses_tested_capabilities(
    client: httpx.AsyncClient, app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_discovery(base_url: str, api_key: str | None) -> list[str]:
        return ["model-a", "model-b"]

    monkeypatch.setattr("app.services.registry.probe_provider", fake_discovery)
    monkeypatch.setattr("app.services.capability_probes.probe_capability", _fake_probe)

    created = await client.post(
        "/v1/config/providers",
        json={
            "name": "external-chat",
            "base_url": "https://api.example.invalid/v1",
            "api_key": "sk-secret-value",
            "test_connection": True,
        },
    )
    assert created.status_code == 201, created.text
    assert "sk-secret-value" not in created.text
    provider = created.json()["provider"]
    assert provider["has_key"] is True
    assert created.json()["models"] == ["model-a", "model-b"]

    async with app.state.db.session_factory() as session:
        row = (
            await session.execute(select(Provider).where(Provider.id == provider["id"]))
        ).scalar_one()
        assert row.api_key_enc is not None
        assert b"sk-secret-value" not in bytes(row.api_key_enc)
        assert box(app.state.settings).decrypt(row.api_key_enc) == "sk-secret-value"

    model = await _model(client, provider["id"], "model-a")
    assert model["tested_capabilities"] == []

    unsupported = await client.put("/v1/config/roles/fs-vision", json={"model_id": model["id"]})
    assert unsupported.status_code == 422
    assert unsupported.json()["code"] == "assignment_rejected"
    assert "missing_capability:vision" in unsupported.json()["reasons"]

    probed = await client.post(f"/v1/config/models/{model['id']}/probe", json={"capabilities": []})
    assert probed.status_code == 200, probed.text
    assert {result["status"] for result in probed.json()["results"]} == {"tested"}
    async with app.state.db.session_factory() as session:
        probe_events = (
            (await session.execute(select(UsageEvent).where(UsageEvent.consumer == "probe")))
            .scalars()
            .all()
        )
        assert len(probe_events) == 2
        assert {event.role for event in probe_events} == {"probe:chat", "probe:structured_output"}

    assigned = await client.put("/v1/config/roles/fs-extract", json={"model_id": model["id"]})
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["model"]["gateway_alias"] == "fs-extract"
    assert assigned.json()["suitable"] is True

    roles = await client.get("/v1/config/roles")
    by_alias = {role["alias"]: role for role in roles.json()}
    assert by_alias["fs-extract"]["suitable"] is True
    assert by_alias["fs-vision"]["suitable"] is False

    models = await client.get("/v1/config/models")
    base = next(row for row in models.json() if row["id"] == model["id"])
    assert base["tested_capabilities"] == ["chat", "structured_output"]
    assert base["gateway_alias"] is None


@pytest.mark.asyncio
async def test_deleting_an_unused_provider_succeeds_and_is_audited(
    app: Any, client: httpx.AsyncClient
) -> None:
    from app.db.models import AuditLog, Provider

    created = await client.post(
        "/v1/config/providers",
        json={
            "name": "unused-provider",
            "base_url": "https://unused.example.invalid/v1",
            "api_key": "sk-unused",
            "test_connection": False,
        },
    )
    assert created.status_code == 201, created.text
    provider = created.json()["provider"]

    deleted = await client.delete(f"/v1/config/providers/{provider['id']}")
    assert deleted.status_code == 204, deleted.text
    assert deleted.content == b""

    listed = await client.get("/v1/config/providers")
    assert all(row["id"] != provider["id"] for row in listed.json())
    async with app.state.db.session_factory() as session:
        assert await session.get(Provider, provider["id"]) is None
        audits = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "provider_deleted",
                        AuditLog.object_id == provider["id"],
                    )
                )
            )
            .scalars()
            .all()
        )
    assert len(audits) == 1
    assert audits[0].detail == {
        "name": "unused-provider",
        "base_url": "https://unused.example.invalid/v1",
        "is_local": False,
    }
    assert audits[0].actor_id is not None
    assert "sk-unused" not in str(audits[0].detail)


@pytest.mark.asyncio
async def test_deleting_a_provider_with_models_or_roles_is_refused_with_the_usage(
    app: Any, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.db.models import ModelRecord, Provider

    monkeypatch.setattr("app.services.registry.probe_provider", _fake_provider_list)
    monkeypatch.setattr("app.services.capability_probes.probe_capability", _fake_probe)
    provider = await _provider(client, "used-provider")
    model = await _model(client, provider["id"], "model-a")
    probed = await client.post(f"/v1/config/models/{model['id']}/probe", json={})
    assert probed.status_code == 200, probed.text
    assigned = await client.put("/v1/config/roles/fs-extract", json={"model_id": model["id"]})
    assert assigned.status_code == 200, assigned.text

    refused = await client.delete(f"/v1/config/providers/{provider['id']}")
    assert refused.status_code == 409, refused.text
    body = refused.json()
    assert body["code"] == "provider_in_use"
    assert "model model-a" in body["reasons"]
    assert "role fs-extract" in body["reasons"]
    assert "model-a" in body["detail"]

    async with app.state.db.session_factory() as session:
        assert await session.get(Provider, provider["id"]) is not None
        assert await session.get(ModelRecord, model["id"]) is not None


@pytest.mark.asyncio
async def test_deleting_a_provider_referenced_by_the_setup_wizard_is_refused(
    app: Any, client: httpx.AsyncClient
) -> None:
    from app.core.ids import utcnow
    from app.db.models import Provider, Setting

    created = await client.post(
        "/v1/config/providers",
        json={
            "name": "setup-provider",
            "base_url": "https://setup.example.invalid/v1",
            "test_connection": False,
        },
    )
    assert created.status_code == 201, created.text
    provider = created.json()["provider"]
    async with app.state.db.session_factory() as session:
        session.add(
            Setting(
                key="setup.provider",
                value={"provider_id": provider["id"], "name": "setup-provider"},
                updated_at=utcnow(),
            )
        )
        await session.commit()

    refused = await client.delete(f"/v1/config/providers/{provider['id']}")
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "provider_in_use"
    assert refused.json()["reasons"] == ["setup wizard"]
    async with app.state.db.session_factory() as session:
        assert await session.get(Provider, provider["id"]) is not None


@pytest.mark.asyncio
async def test_creating_a_second_provider_with_the_same_name_is_refused(
    client: httpx.AsyncClient,
) -> None:
    created = await client.post(
        "/v1/config/providers",
        json={
            "name": "duplicate-provider",
            "base_url": "https://first.example.invalid/v1",
            "test_connection": False,
        },
    )
    assert created.status_code == 201, created.text
    duplicate = await client.post(
        "/v1/config/providers",
        json={
            "name": "duplicate-provider",
            "base_url": "https://second.example.invalid/v1",
            "test_connection": False,
        },
    )
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["code"] == "provider_exists"
    listed = await client.get("/v1/config/providers")
    matching = [row for row in listed.json() if row["name"] == "duplicate-provider"]
    assert len(matching) == 1
    assert matching[0]["base_url"] == "https://first.example.invalid/v1"


@pytest.mark.asyncio
async def test_deleting_a_missing_provider_answers_not_found(client: httpx.AsyncClient) -> None:
    missing = await client.delete("/v1/config/providers/prv_missing")
    assert missing.status_code == 404
    assert missing.json()["code"] == "not_found"


class _FakeHTTP:
    calls: ClassVar[list[str]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def request(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,
        headers: dict[str, str] | None = None,
        request_timeout: float | None = None,
    ) -> httpx.Response:
        _FakeHTTP.calls.append(url)
        return httpx.Response(
            200,
            json={
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 1},
            },
        )


@pytest.mark.asyncio
async def test_data_flow_blocks_before_transport_and_uses_only_an_allowed_fallback(
    client: httpx.AsyncClient, app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.services.registry.probe_provider", _fake_provider_list)
    monkeypatch.setattr("app.services.capability_probes.probe_capability", _fake_probe)
    external = await _provider(client, "external-chat")
    external_model = await _model(client, external["id"], "external-model")
    await client.post(f"/v1/config/models/{external_model['id']}/probe", json={})
    assigned = await client.put("/v1/config/roles/fs-chat", json={"model_id": external_model["id"]})
    assert assigned.status_code == 200, assigned.text

    local = await _provider(client, "local-chat", is_local=True)
    local_model = await _model(client, local["id"], "local-model")
    await client.post(f"/v1/config/models/{local_model['id']}/probe", json={})
    fallback = await client.put("/v1/config/roles/fs-verify", json={"model_id": local_model["id"]})
    assert fallback.status_code == 200, fallback.text

    blocked = await client.put(
        "/v1/config/data-flow", json={"allow_external": False, "fallback_alias": None}
    )
    assert blocked.status_code == 200

    _FakeHTTP.calls = []
    monkeypatch.setattr(gateway, "OutboundHTTP", _FakeHTTP)
    headers = {
        "Authorization": f"Bearer {app.state.settings.internal_llm_key.get_secret_value()}",
        "X-FS-Consumer": "pipeline",
        "X-FS-Data-Classes": "user_input",
        "X-FS-Purpose": "query",
    }
    body = {
        "model": "fs-chat",
        "messages": [{"role": "user", "content": "some user text"}],
    }
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as internal:
        refused = await internal.post(
            "/internal/llm/v1/chat/completions", json=body, headers=headers
        )
        assert refused.status_code == 403, refused.text
        assert refused.json()["error"]["code"] == "data_flow_blocked"
        # The transport test: no request reached the forbidden provider at all.
        assert _FakeHTTP.calls == []

        allowed = await client.put(
            "/v1/config/data-flow",
            json={"allow_external": False, "fallback_alias": "fs-verify"},
        )
        assert allowed.status_code == 200
        served = await internal.post(
            "/internal/llm/v1/chat/completions", json=body, headers=headers
        )
        assert served.status_code == 200, served.text
        assert len(_FakeHTTP.calls) == 1
        assert _FakeHTTP.calls[0].startswith("http://local.example.invalid/v1")

    restored = await client.put(
        "/v1/config/data-flow", json={"allow_external": True, "fallback_alias": None}
    )
    assert restored.status_code == 200


async def _fake_provider_list(base_url: str, api_key: str | None) -> list[str]:
    return ["model-a"]


@pytest.mark.asyncio
async def test_four_eyes_is_an_instance_policy_with_environment_fallback(
    app: Any, client: httpx.AsyncClient
) -> None:
    from app.db.models import AuditLog
    from sqlalchemy import select

    initial = await client.get("/v1/config/four-eyes")
    assert initial.status_code == 200
    assert initial.json() == {"enabled": False, "source": "environment"}

    enabled = await client.put("/v1/config/four-eyes", json={"enabled": True})
    assert enabled.status_code == 200
    assert enabled.json() == {"enabled": True, "source": "instance"}

    body = {
        "input": {"type": "text", "text": "# Housing\n\nRents rose by 4 percent."},
        "metadata": {
            "title": "Four-eyes report",
            "publisher": "Federal Criminal Police Office (BKA)",
            "license": "dl-de/by-2-0",
            "redistribution": "full_text",
            "domain_tags": ["housing"],
            "language": "en",
        },
    }
    submitted = await client.post("/v1/documents", json=body)
    assert submitted.status_code == 202, submitted.text
    document_id = submitted.json()["document"]["id"]
    approval = {
        "license_confirmed": True,
        "redistribution": "full_text",
        "source_quality": "B",
    }
    blocked = await client.post(f"/v1/documents/{document_id}/approve", json=approval)
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "four_eyes_required"

    disabled = await client.put("/v1/config/four-eyes", json={"enabled": False})
    assert disabled.status_code == 200
    approved = await client.post(f"/v1/documents/{document_id}/approve", json=approval)
    assert approved.status_code == 200, approved.text

    async with app.state.db.session_factory() as session:
        audits = (
            (
                await session.execute(
                    select(AuditLog)
                    .where(AuditLog.action == "four_eyes_changed")
                    .order_by(AuditLog.created_at)
                )
            )
            .scalars()
            .all()
        )
    assert len(audits) == 2
    assert audits[0].detail["enabled"] is True
    assert audits[1].detail["enabled"] is False
    assert all(audit.actor_id for audit in audits)


@pytest.mark.asyncio
async def test_four_eyes_environment_default_is_kept_until_an_instance_value_exists(
    app: Any, client: httpx.AsyncClient
) -> None:
    app.state.settings.four_eyes_enabled = True

    inherited = await client.get("/v1/config/four-eyes")
    assert inherited.status_code == 200
    assert inherited.json() == {"enabled": True, "source": "environment"}

    overridden = await client.put("/v1/config/four-eyes", json={"enabled": False})
    assert overridden.status_code == 200
    assert overridden.json() == {"enabled": False, "source": "instance"}

    still_instance = await client.get("/v1/config/four-eyes")
    assert still_instance.json() == {"enabled": False, "source": "instance"}


@pytest.mark.asyncio
async def test_backup_status_reads_only_recorded_metadata(
    app: Any, client: httpx.AsyncClient
) -> None:
    from app.core.ids import utcnow
    from app.db.models import Setting

    empty = await client.get("/v1/config/backup")
    assert empty.status_code == 200
    assert empty.json()["last_backup_at"] is None

    async with app.state.db.session_factory() as session:
        session.add(
            Setting(
                key="backup.last_run",
                value={
                    "created_at": "2026-11-29T13:37:36Z",
                    "documents": 661,
                    "users": 5,
                    "raw_versions": 3,
                    "raw_bytes": 591367,
                    "git": "abcdef0123456789",
                    "sha256": "abc123",
                },
                updated_at=utcnow(),
            )
        )
        await session.commit()

    status = await client.get("/v1/config/backup")
    assert status.status_code == 200
    body = status.json()
    assert body["last_backup_at"] == "2026-11-29T13:37:36Z"
    assert body["documents"] == 661
    assert body["raw_versions"] == 3
    assert body["git_commit"] == "abcdef0123456789"
    assert "app.dump" not in str(body)

    async with app.state.db.session_factory() as session:
        row = await session.get(Setting, "backup.last_run")
        assert row is not None
        row.value = {"created_at": "not-a-date"}
        await session.commit()
    malformed = await client.get("/v1/config/backup")
    assert malformed.status_code == 200
    assert malformed.json()["last_backup_at"] is None


@pytest.mark.asyncio
async def test_persona_preview_renders_the_fixed_sample_without_a_check(
    app: Any, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.v1.config as config_route
    from app.contracts.api import ConsistencyInfo, Rendering
    from app.core.ids import utcnow
    from app.rendering.service import RenderOutcome

    calls: list[dict[str, Any]] = []

    class FakeRenderingService:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def render(
            self, result: Any, *, persona_id: str, language: str, **_kwargs: Any
        ) -> Any:
            calls.append({"result": result.id, "persona_id": persona_id, "language": language})
            return RenderOutcome(
                rendering=Rendering(
                    persona_id=persona_id,
                    persona_version=1,
                    language=language,
                    text="The 8 percent figure is real for new leases [E1].",
                    model_id="fs-chat",
                    consistency=ConsistencyInfo(passed=True),
                    created_at=utcnow(),
                )
            )

    monkeypatch.setattr(config_route, "RenderingService", FakeRenderingService)
    response = await client.post("/v1/config/personas/analyst/preview", json={"language": "de"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["persona_name"]
    assert body["language"] == "de"
    assert body["sample_claim"] == "Rents rose by 8 percent in 2025."
    assert body["consistency"]["passed"] is True
    assert body["text"].startswith("The 8 percent figure")
    assert calls == [{"result": "fc_preview", "persona_id": "analyst", "language": "de"}]

    missing = await client.post("/v1/config/personas/unknown/preview", json={})
    assert missing.status_code == 404
    unsupported = await client.post("/v1/config/personas/analyst/preview", json={"language": "xx"})
    assert unsupported.status_code == 422


@pytest.mark.asyncio
async def test_instance_budget_is_editable_and_audited(app: Any, client: httpx.AsyncClient) -> None:
    from app.db.models import AuditLog
    from sqlalchemy import select

    initial = await client.get("/v1/config/instance-budget")
    assert initial.status_code == 200
    body = initial.json()
    assert body["monthly_budget_usd"] == 15.0
    assert body["spent_usd"] >= 0
    assert body["remaining_usd"] == pytest.approx(15.0 - body["spent_usd"], abs=1e-6)

    updated = await client.put("/v1/config/instance-budget", json={"monthly_budget_usd": 42.5})
    assert updated.status_code == 200, updated.text
    assert updated.json()["monthly_budget_usd"] == 42.5
    assert updated.json()["spent_usd"] == pytest.approx(body["spent_usd"], abs=1e-6)
    assert updated.json()["remaining_usd"] == pytest.approx(42.5 - body["spent_usd"], abs=1e-6)

    async with app.state.db.session_factory() as session:
        audit = (
            await session.execute(
                select(AuditLog).where(AuditLog.action == "instance_budget_changed")
            )
        ).scalar_one()
    assert audit.detail["previous_usd"] == 15.0
    assert audit.detail["monthly_budget_usd"] == 42.5
    assert audit.actor_id is not None

    invalid = await client.put("/v1/config/instance-budget", json={"monthly_budget_usd": 0})
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_ops_status_reports_indexing_and_low_budget(
    app: Any, client: httpx.AsyncClient
) -> None:
    status = await client.get("/v1/config/ops")
    assert status.status_code == 200
    body = status.json()
    assert body["active_indexing"] >= 0
    assert body["aborted_indexing"] >= 0
    assert body["budget_low"] is False

    await client.put("/v1/config/instance-budget", json={"monthly_budget_usd": 0.01})
    low = await client.get("/v1/config/ops")
    assert low.status_code == 200
    assert low.json()["budget_low"] is True


async def _key_holder(app: Any, permissions: list[str]) -> tuple[str, str]:
    """A new user holding exactly ``permissions`` and an API key for that user."""
    from app.core.ids import new_id, utcnow
    from app.core.security import hash_password
    from app.db.models import User
    from app.services.auth import create_api_key

    async with app.state.db.session_factory() as session:
        user = User(
            id=new_id("usr"),
            email=f"gate-{new_id('x')}@test.invalid",
            display_name="Gate tester",
            password_hash=hash_password("correct-horse-battery-9"),
            roles=[],
            permissions=permissions,
            denied_permissions=[],
            is_active=True,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(user)
        await session.flush()
        _row, token = await create_api_key(
            session, user=user, name="gate-policy", permissions=permissions
        )
        await session.commit()
    return user.id, token


@pytest.mark.asyncio
async def test_the_gate_minimum_defaults_to_b_before_anyone_saves_it(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/v1/config/gate")
    assert response.status_code == 200
    assert response.json() == {
        "min_quality": "B",
        "default_min_quality": "B",
        "updated_at": None,
        "updated_by": None,
    }


@pytest.mark.asyncio
async def test_saving_the_gate_minimum_stores_it_and_audits_the_previous_value(
    app: Any, client: httpx.AsyncClient, settings: Any
) -> None:
    from app.db.models import AuditLog, Instance, User

    async with app.state.db.session_factory() as session:
        admin_id = str(
            (
                await session.execute(
                    select(User.id).where(User.email == settings.bootstrap_admin_email)
                )
            ).scalar_one()
        )
    saved = await client.put(
        "/v1/config/gate", json={"min_quality": "D", "note": "operator lowered it"}
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["min_quality"] == "D"
    assert body["default_min_quality"] == "B"
    assert body["updated_by"] == admin_id
    assert body["updated_at"] is not None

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
        "note": "operator lowered it",
    }
    assert audits[0].actor_id == admin_id
    assert audits[0].actor_type == "user"

    fetched = await client.get("/v1/config/gate")
    assert fetched.json()["min_quality"] == "D"
    assert fetched.json()["updated_at"] == body["updated_at"]


@pytest.mark.asyncio
async def test_saving_the_same_gate_minimum_writes_no_second_audit_row(
    app: Any, client: httpx.AsyncClient
) -> None:
    from app.db.models import AuditLog

    first = await client.put("/v1/config/gate", json={"min_quality": "D", "note": "first"})
    assert first.status_code == 200, first.text
    second = await client.put("/v1/config/gate", json={"min_quality": "D", "note": "second"})
    assert second.status_code == 200, second.text
    assert second.json()["min_quality"] == "D"
    assert second.json()["updated_at"] == first.json()["updated_at"]
    async with app.state.db.session_factory() as session:
        audits = list(
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.action == "gate_min_quality_changed")
                )
            ).scalars()
        )
    assert len(audits) == 1
    assert audits[0].detail["note"] == "first"


@pytest.mark.parametrize("grade", ["E", "b"])
@pytest.mark.asyncio
async def test_the_gate_minimum_accepts_only_an_uppercase_source_grade(
    app: Any, client: httpx.AsyncClient, grade: str
) -> None:
    from app.db.models import AuditLog, Instance

    response = await client.put("/v1/config/gate", json={"min_quality": grade})
    assert response.status_code == 422
    async with app.state.db.session_factory() as session:
        instance = (await session.execute(select(Instance).limit(1))).scalar_one()
        audits = list(
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.action == "gate_min_quality_changed")
                )
            ).scalars()
        )
    assert instance.gate_min_quality is None
    assert audits == []


@pytest.mark.asyncio
async def test_the_gate_minimum_requires_config_manage_and_accepts_an_owners_api_key(
    app: Any,
) -> None:
    _denied_owner, denied_key = await _key_holder(app, [])
    allowed_owner, allowed_key = await _key_holder(app, ["config:manage"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bare:
        denied = await bare.get(
            "/v1/config/gate", headers={"Authorization": f"Bearer {denied_key}"}
        )
        assert denied.status_code == 403
        assert denied.json()["code"] == "permission_denied"

        allowed = await bare.get(
            "/v1/config/gate", headers={"Authorization": f"Bearer {allowed_key}"}
        )
        assert allowed.status_code == 200, allowed.text
        saved = await bare.put(
            "/v1/config/gate",
            json={"min_quality": "C", "note": "through the owner's key"},
            headers={"Authorization": f"Bearer {allowed_key}"},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["min_quality"] == "C"
        assert saved.json()["updated_by"] == allowed_owner


@pytest.mark.asyncio
async def test_bootstrap_sets_the_gate_minimum_only_when_the_flag_is_given(
    app: Any, client: httpx.AsyncClient, settings: Any
) -> None:
    from app.cli import bootstrap
    from app.db.models import AuditLog, Instance

    # The fixture bootstrap ran without the flag: the default B applies and nothing is stored.
    before = await client.get("/v1/config/gate")
    assert before.json()["min_quality"] == "B"
    assert before.json()["updated_at"] is None

    assert await bootstrap(settings, print_api_key=False, gate_min_quality="D") == 0

    after = await client.get("/v1/config/gate")
    assert after.json()["min_quality"] == "D"
    assert after.json()["updated_at"] is not None
    assert after.json()["updated_by"] is None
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
        "note": "bootstrap",
    }
    assert audits[0].actor_id is None
    assert audits[0].actor_type == "system"


@pytest.mark.asyncio
async def test_direct_index_starts_off_for_the_instance_and_every_account(
    client: httpx.AsyncClient,
) -> None:
    policy = await client.get("/v1/config/direct-index")
    assert policy.status_code == 200, policy.text
    assert policy.json() == {
        "enabled": False,
        "effective": False,
        "suspended_reason": None,
        "updated_at": None,
        "updated_by": None,
    }
    instance = await client.get("/v1/instance")
    assert instance.json()["features"]["direct_index"] is False


@pytest.mark.asyncio
async def test_enabling_direct_index_is_audited_and_a_same_value_write_is_a_no_op(
    app: Any, client: httpx.AsyncClient, settings: Any
) -> None:
    from app.db.models import AuditLog, Instance, User

    async with app.state.db.session_factory() as session:
        admin_id = str(
            (
                await session.execute(
                    select(User.id).where(User.email == settings.bootstrap_admin_email)
                )
            ).scalar_one()
        )
    first = await client.put(
        "/v1/config/direct-index",
        json={"enabled": True, "note": "trusted newsroom"},
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["enabled"] is True
    assert body["effective"] is True
    assert body["suspended_reason"] is None
    assert body["updated_by"] == admin_id
    assert body["updated_at"] is not None

    second = await client.put(
        "/v1/config/direct-index",
        json={"enabled": True, "note": "second note"},
    )
    assert second.status_code == 200, second.text
    assert second.json()["updated_at"] == body["updated_at"]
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
    assert instance.direct_index_updated_by == admin_id
    assert len(audits) == 1
    assert audits[0].detail == {
        "enabled": True,
        "previous_enabled": False,
        "effective_after": True,
        "suspended_reason": None,
        "note": "trusted newsroom",
    }
    assert audits[0].actor_id == admin_id
    assert audits[0].actor_type == "user"


@pytest.mark.asyncio
async def test_four_eyes_suspends_the_stored_mode_and_turning_it_off_resumes_it(
    app: Any, client: httpx.AsyncClient
) -> None:
    from app.db.models import AuditLog

    enabled = await client.put(
        "/v1/config/direct-index", json={"enabled": True, "note": "trusted newsroom"}
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["effective"] is True

    four_eyes_on = await client.put("/v1/config/four-eyes", json={"enabled": True})
    assert four_eyes_on.status_code == 200, four_eyes_on.text
    suspended = await client.get("/v1/config/direct-index")
    assert suspended.status_code == 200
    assert suspended.json()["enabled"] is True
    assert suspended.json()["effective"] is False
    assert suspended.json()["suspended_reason"] == "four_eyes"
    instance_view = await client.get("/v1/instance")
    assert instance_view.json()["features"]["direct_index"] is False

    four_eyes_off = await client.put("/v1/config/four-eyes", json={"enabled": False})
    assert four_eyes_off.status_code == 200, four_eyes_off.text
    resumed = await client.get("/v1/config/direct-index")
    assert resumed.json()["enabled"] is True
    assert resumed.json()["effective"] is True
    assert resumed.json()["suspended_reason"] is None

    async with app.state.db.session_factory() as session:
        direct_audits = list(
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.action == "direct_index_changed")
                )
            ).scalars()
        )
        four_eyes_audits = (
            (
                await session.execute(
                    select(AuditLog)
                    .where(AuditLog.action == "four_eyes_changed")
                    .order_by(AuditLog.created_at)
                )
            )
            .scalars()
            .all()
        )
    # Turning four-eyes off resumes the stored mode; no second direct-index audit row.
    assert len(direct_audits) == 1
    assert four_eyes_audits[0].detail["suspended_direct_index"] is True
    assert "suspended_direct_index" not in four_eyes_audits[1].detail


@pytest.mark.asyncio
async def test_the_direct_index_mode_requires_config_manage(app: Any) -> None:
    _denied_owner, denied_key = await _key_holder(app, [])
    allowed_owner, allowed_key = await _key_holder(app, ["config:manage"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bare:
        denied = await bare.get(
            "/v1/config/direct-index", headers={"Authorization": f"Bearer {denied_key}"}
        )
        assert denied.status_code == 403
        assert denied.json()["code"] == "permission_denied"

        allowed = await bare.put(
            "/v1/config/direct-index",
            json={"enabled": True, "note": "through the owner's key"},
            headers={"Authorization": f"Bearer {allowed_key}"},
        )
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["updated_by"] == allowed_owner


@pytest.mark.asyncio
async def test_bootstrap_enables_the_mode_only_when_the_flag_is_given(
    app: Any, client: httpx.AsyncClient, settings: Any
) -> None:
    from app.cli import bootstrap
    from app.db.models import AuditLog, User

    before = await client.get("/v1/config/direct-index")
    assert before.json()["enabled"] is False
    assert before.json()["updated_at"] is None

    assert await bootstrap(settings, print_api_key=False, direct_index=True) == 0

    after = await client.get("/v1/config/direct-index")
    assert after.json()["enabled"] is True
    assert after.json()["effective"] is True
    assert after.json()["updated_by"] is None
    async with app.state.db.session_factory() as session:
        instance_user = (
            await session.execute(select(User).where(User.email == settings.bootstrap_admin_email))
        ).scalar_one()
        audits = list(
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.action == "direct_index_changed")
                )
            ).scalars()
        )
    # The bootstrap flag enables the mode only; the administrator's account stays off.
    assert instance_user.direct_index_allowed is False
    assert len(audits) == 1
    assert audits[0].actor_id is None
    assert audits[0].actor_type == "system"
    assert audits[0].detail["note"] == "bootstrap"
