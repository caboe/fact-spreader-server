"""Two-instance federation harness (IMPLEMENT_V2 Phase 1, ``make federation-check``).

Two real applications, two Postgres databases in one container, and an injected transport
that routes by host. No socket, no model and no external service: the sync job runs inline,
so the test is deterministic.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
import pytest
from app.cli import bootstrap
from app.contracts.enums import PERMISSIONS
from app.core.config import Settings
from app.core.ids import new_id, sha256_text, utcnow
from app.db.base import Base
from app.db.models import Document, FederationPeer, User
from app.db.models import Instance as InstanceRow
from app.db.session import Database
from app.main import create_app
from app.services.auth import create_api_key
from app.services.federation.changes import record_document_change
from app.services.federation.identity import (
    active_instance_key,
    decrypt_private_key,
    fingerprint,
    generate_key_pair,
)
from app.services.federation.nonces import InMemoryNonceStore, RedisNonceStore
from app.services.federation.signature import sign_headers
from app.services.federation.sync import enqueue_sync, run_federation_sync_job
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = [pytest.mark.integration, pytest.mark.federation]

A_HOST = "a.test"
B_HOST = "b.test"
STUB_HOST = "fed2.test"


class RoutingTransport(httpx.AsyncBaseTransport):
    """Dispatch a request to the app that owns the host; never opens a socket."""

    def __init__(self, transports: dict[str, httpx.AsyncBaseTransport]) -> None:
        self._transports = transports

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        transport = self._transports.get(request.url.host or "")
        if transport is None:
            raise httpx.ConnectError(f"no route to {request.url.host}", request=request)
        return await transport.handle_async_request(request)


@dataclass
class Instance:
    host: str
    settings: Settings
    app: Any
    api_key: str
    database: Database


@dataclass
class FederationEnv:
    a: Instance
    b: Instance
    transport: RoutingTransport
    stub: dict[str, Any] = field(default_factory=dict)


def _settings_for(database_url: str, host: str) -> Settings:
    return Settings(
        app_env="test",
        database_url=database_url,
        redis_url="redis://127.0.0.1:6399/15",
        public_base_url=f"http://{host}",
        app_secret_key=SecretStr("test-app-secret-" + "x" * 32),
        internal_llm_key=SecretStr("test-internal-key"),
        setup_token=SecretStr("test-setup-token"),
        lightrag_internal_key=SecretStr("test-lightrag-key"),
        deepseek_api_key=SecretStr("test-provider-key"),
        bootstrap_admin_email="admin@test.invalid",
        bootstrap_admin_password=SecretStr("test-admin-password"),
        publisher_list_path="../methodology/publishers.json",
        checklist_dir="../methodology/checklists",
        pattern_list_path="../methodology/patterns.json",
        fixture_corpus_dir="../tests/fixtures/corpus",
        supported_languages=["en", "de", "fr", "es"],
        federation_allow_insecure_http=True,
        federation_enabled=True,
    )


async def _make_databases(base_url: str, names: list[str]) -> None:
    engine = create_async_engine(base_url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as connection:
        for name in names:
            await connection.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()


async def _drop_databases(base_url: str, names: list[str]) -> None:
    engine = create_async_engine(base_url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as connection:
        for name in names:
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    await engine.dispose()


def _db_url(base_url: str, name: str) -> str:
    return base_url.rsplit("/", 1)[0] + "/" + name


async def _create_schema(database_url: str) -> None:
    engine = create_async_engine(database_url)
    async with engine.begin() as connection:
        await connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await connection.run_sync(Base.metadata.create_all)
    await engine.dispose()


async def _api_key(settings: Settings) -> str:
    database = Database(settings)
    async with database.session_factory() as session:
        admin = (
            await session.execute(select(User).where(User.email == settings.bootstrap_admin_email))
        ).scalar_one()
        assert set(admin.permissions or []) == set(PERMISSIONS)
        _row, plaintext = await create_api_key(
            session, user=admin, name="federation-check", permissions=list(PERMISSIONS)
        )
        await session.commit()
    await database.dispose()
    return plaintext


def _stub_instance(payload: dict[str, Any]) -> httpx.AsyncBaseTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/v1/instance":
            return httpx.Response(404, json={"code": "not_found"})
        return httpx.Response(200, json=payload)

    return httpx.MockTransport(handler)


def _stub_payload(*, protocol: str, instance_id: str, public_key: str) -> dict[str, Any]:
    return {
        "instance_id": instance_id,
        "name": "Stub peer",
        "protocol_version": "fcp/1",
        "setup_complete": True,
        "federation": {
            "protocol_version": protocol,
            "keys": [
                {
                    "kid": "key_stub",
                    "alg": "Ed25519",
                    "public_key": public_key,
                    "created_at": "2026-01-01T00:00:00Z",
                    "retired_at": None,
                }
            ],
        },
    }


@pytest.fixture()
async def federation(postgres: str) -> AsyncIterator[FederationEnv]:
    suffix = uuid4().hex[:8]
    names = [f"fed_{suffix}_a", f"fed_{suffix}_b"]
    await _make_databases(postgres, names)
    settings_a = _settings_for(_db_url(postgres, names[0]), A_HOST)
    settings_b = _settings_for(_db_url(postgres, names[1]), B_HOST)
    await _create_schema(settings_a.database_url)
    await _create_schema(settings_b.database_url)
    await bootstrap(settings_a, print_api_key=False)
    await bootstrap(settings_b, print_api_key=False)
    api_key_a = await _api_key(settings_a)
    api_key_b = await _api_key(settings_b)
    stub_payload = _stub_payload(
        protocol="fcp-fed/1",
        instance_id="inst_stub",
        public_key=generate_key_pair()[1],
    )
    stub_transport = _stub_instance(stub_payload)
    app_a = create_app(settings_a)
    app_b = create_app(settings_b)
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(app_a.router.lifespan_context(app_a))
        await stack.enter_async_context(app_b.router.lifespan_context(app_b))
        transports: dict[str, httpx.AsyncBaseTransport] = {
            A_HOST: httpx.ASGITransport(app=app_a),
            B_HOST: httpx.ASGITransport(app=app_b),
            STUB_HOST: stub_transport,
        }
        routing = RoutingTransport(transports)
        for application in (app_a, app_b):
            application.state.federation_nonces = InMemoryNonceStore()
            application.state.federation_transport = routing
        env = FederationEnv(
            a=Instance(A_HOST, settings_a, app_a, api_key_a, Database(settings_a)),
            b=Instance(B_HOST, settings_b, app_b, api_key_b, Database(settings_b)),
            transport=routing,
            stub={"payload": stub_payload},
        )
        try:
            yield env
        finally:
            await env.a.database.dispose()
            await env.b.database.dispose()
    await _drop_databases(postgres, names)


def _client(instance: Instance) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=instance.app),
        base_url=f"http://{instance.host}",
        headers={"Authorization": f"Bearer {instance.api_key}"},
    )


async def _add_approved_metadata_document(instance: Instance, *, title: str) -> str:
    async with instance.database.session_factory() as session:
        own = (
            await session.execute(select(User).where(User.email == "admin@test.invalid"))
        ).scalar_one()
        row = (await session.execute(select(InstanceRow).limit(1))).scalar_one()
        document_id = new_id("doc")
        document = Document(
            id=document_id,
            title=title,
            publisher="Peer Press",
            authors=["A. Author"],
            publication_date=None,
            url="https://peer.example/report",
            doi=None,
            dataset_id=None,
            source_quality="A",
            source_quality_basis={"source": "shipped_list", "entry": "peer"},
            domain_tags=["economy"],
            language="en",
            license="CC-BY-4.0",
            redistribution="metadata_only",
            origin_instance_id=row.id,
            origin_document_id=document_id,
            origin_version=1,
            content_hash=sha256_text(title),
            state="approved",
            version=1,
            content_type="text/markdown",
            warnings=[],
            figures=[],
            approved_by=own.id,
            approved_at=utcnow(),
            deleted=False,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(document)
        await session.flush()
        await record_document_change(session, document=document)
        await session.commit()
    return document_id


async def _own_instance_id(instance: Instance) -> str:
    async with instance.database.session_factory() as session:
        return str((await session.execute(select(InstanceRow).limit(1))).scalar_one().id)


async def _peer_signature(instance: Instance) -> tuple[Any, str]:
    """Return (private key, keyid) for signing as this instance."""
    async with instance.database.session_factory() as session:
        row = (await session.execute(select(InstanceRow).limit(1))).scalar_one()
        key_row = await active_instance_key(session)
        assert key_row is not None
        return (
            decrypt_private_key(instance.settings, key_row),
            f"{row.id}/{key_row.kid}",
        )


async def _sync(instance: Instance, peer_instance_id: str) -> int:
    async with instance.database.session_factory() as session:
        peer = (
            await session.execute(
                select(FederationPeer).where(FederationPeer.instance_id == peer_instance_id)
            )
        ).scalar_one()
        job = await enqueue_sync(session, peer=peer)
        await session.commit()
        return await run_federation_sync_job(
            session,
            settings=instance.settings,
            transport=instance.app.state.federation_transport,
            job=job,
        )


async def _register_pair(env: FederationEnv) -> None:
    async with _client(env.a) as client_a, _client(env.b) as client_b:
        registered = await client_a.post(
            "/api/federation/peers",
            json={"base_url": f"http://{B_HOST}", "pull": True},
        )
        assert registered.status_code == 201, registered.text
        peer = registered.json()
        assert peer["pull"] is True
        assert peer["serve"] is False
        assert peer["trust_cap"] == "B"
        assert peer["approval_mode"] == "review"
        assert peer["fingerprint"]
        serving = await client_b.post(
            "/api/federation/peers",
            json={"base_url": f"http://{A_HOST}", "serve": True},
        )
        assert serving.status_code == 201, serving.text


async def test_two_instances_pull_and_queue_a_metadata_only_document(
    federation: FederationEnv,
) -> None:
    await _register_pair(federation)
    b_instance_id = await _own_instance_id(federation.b)
    document_id = await _add_approved_metadata_document(federation.b, title="Peer report")

    assert await _sync(federation.a, b_instance_id) == 1

    async with _client(federation.a) as client_a:
        queue = await client_a.get("/v1/review/queue", params={"origin": "imported"})
        assert queue.status_code == 200, queue.text
        data = queue.json()["data"]
        assert len(data) == 1
        imported_document = data[0]
        assert imported_document["origin_instance_id"] == b_instance_id
        assert imported_document["via_instance_id"] == b_instance_id
        assert imported_document["origin_version"] == 1
        assert imported_document["state"] == "received"
        assert imported_document["source_quality"] == "B"
        assert imported_document["source_quality_basis"]["declared_grade"] == "A"
        assert imported_document["peer_approved_at"]
        assert {item["code"] for item in imported_document["warnings"]} >= {"federation_no_content"}
        assert imported_document["approval"] is None
        approve = await client_a.post(
            f"/v1/documents/{imported_document['id']}/approve",
            json={
                "license_confirmed": True,
                "redistribution": "metadata_only",
                "source_quality": "B",
            },
        )
        assert approve.status_code == 409, approve.text
        assert approve.json()["code"] == "no_content"

    async with federation.a.database.session_factory() as session:
        peer = (
            await session.execute(
                select(FederationPeer).where(FederationPeer.instance_id == b_instance_id)
            )
        ).scalar_one()
        cursor_before = peer.last_cursor
    assert await _sync(federation.a, b_instance_id) == 0
    async with federation.a.database.session_factory() as session:
        peer = (
            await session.execute(
                select(FederationPeer).where(FederationPeer.instance_id == b_instance_id)
            )
        ).scalar_one()
        assert peer.last_cursor == cursor_before
        documents = (
            (
                await session.execute(
                    select(Document).where(Document.origin_document_id == document_id)
                )
            )
            .scalars()
            .all()
        )
        assert len(documents) == 1
        assert documents[0].content_hash


async def test_unsigned_and_malformed_peer_requests_are_rejected(
    federation: FederationEnv,
) -> None:
    await _register_pair(federation)
    private, keyid = await _peer_signature(federation.a)
    manifest_url = f"http://{B_HOST}/v1/federation/manifest"
    transport = httpx.ASGITransport(app=federation.b.app)

    async with httpx.AsyncClient(transport=transport, base_url=f"http://{B_HOST}") as http:
        for path in (
            "/v1/federation/manifest",
            "/v1/federation/changes",
            "/v1/federation/documents/doc_unknown",
        ):
            unsigned = await http.get(path)
            assert unsigned.status_code == 401, path
            assert unsigned.json()["code"] == "signature_invalid"

        good = sign_headers("GET", manifest_url, private_key=private, keyid=keyid)
        allowed = await http.get("/v1/federation/manifest", headers=good)
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["instance_id"]

        wrong_key = sign_headers(
            "GET", manifest_url, private_key=Ed25519PrivateKey.generate(), keyid=keyid
        )
        wrong = await http.get("/v1/federation/manifest", headers=wrong_key)
        assert wrong.status_code == 401
        assert wrong.json()["code"] == "signature_invalid"

        instance_id = keyid.split("/", 1)[0]
        unknown_kid = sign_headers(
            "GET", manifest_url, private_key=private, keyid=f"{instance_id}/key_missing"
        )
        unknown = await http.get("/v1/federation/manifest", headers=unknown_kid)
        assert unknown.status_code == 401
        assert unknown.json()["code"] == "signature_unknown_key"

        expired_headers = sign_headers(
            "GET",
            manifest_url,
            private_key=private,
            keyid=keyid,
            created=int(datetime.now(UTC).timestamp()) - 400,
        )
        expired = await http.get("/v1/federation/manifest", headers=expired_headers)
        assert expired.status_code == 401
        assert expired.json()["code"] == "signature_expired"

        wrong_authority_headers = sign_headers(
            "GET",
            "http://c.test/v1/federation/manifest",
            private_key=private,
            keyid=keyid,
        )
        wrong_authority = await http.get("/v1/federation/manifest", headers=wrong_authority_headers)
        assert wrong_authority.status_code == 401
        assert wrong_authority.json()["code"] == "signature_invalid"

        replay_headers = sign_headers("GET", manifest_url, private_key=private, keyid=keyid)
        first = await http.get("/v1/federation/manifest", headers=replay_headers)
        assert first.status_code == 200, first.text
        replay = await http.get("/v1/federation/manifest", headers=replay_headers)
        assert replay.status_code == 401
        assert replay.json()["code"] == "signature_replay"

        missing_component = sign_headers("GET", manifest_url, private_key=private, keyid=keyid)
        missing_component["Signature-Input"] = missing_component["Signature-Input"].replace(
            ' "@query"', ""
        )
        missing = await http.get("/v1/federation/manifest", headers=missing_component)
        assert missing.status_code == 401
        assert missing.json()["code"] == "signature_invalid"

    class BrokenRedis:
        async def set(self, *args: object, **kwargs: object) -> object:
            raise ConnectionError("redis is down")

    original_store = federation.b.app.state.federation_nonces
    federation.b.app.state.federation_nonces = RedisNonceStore(BrokenRedis())
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=federation.b.app), base_url=f"http://{B_HOST}"
        ) as http:
            failed_closed = await http.get(
                "/v1/federation/manifest",
                headers=sign_headers("GET", manifest_url, private_key=private, keyid=keyid),
            )
    finally:
        federation.b.app.state.federation_nonces = original_store
    assert failed_closed.status_code == 503
    assert failed_closed.json()["code"] == "federation_unavailable"


async def test_registration_guards_versions_fingerprints_and_identity(
    federation: FederationEnv,
) -> None:
    payload = federation.stub["payload"]
    stub_key = generate_key_pair()[1]
    payload["federation"]["protocol_version"] = "fcp-fed/2"
    payload["federation"]["keys"][0]["public_key"] = stub_key
    async with _client(federation.a) as client_a:
        unsupported = await client_a.post(
            "/api/federation/peers", json={"base_url": f"http://{STUB_HOST}"}
        )
        assert unsupported.status_code == 422, unsupported.text
        assert unsupported.json()["code"] == "unsupported_version"

        payload["federation"]["protocol_version"] = "fcp-fed/1"
        wrong_fingerprint = await client_a.post(
            "/api/federation/peers",
            json={
                "base_url": f"http://{STUB_HOST}",
                "expected_fingerprint": "not-the-key",
            },
        )
        assert wrong_fingerprint.status_code == 409, wrong_fingerprint.text
        assert wrong_fingerprint.json()["code"] == "peer_fingerprint_mismatch"

        created = await client_a.post(
            "/api/federation/peers",
            json={
                "base_url": f"http://{STUB_HOST}",
                "expected_fingerprint": fingerprint(stub_key),
            },
        )
        assert created.status_code == 201, created.text
        assert created.json()["instance_id"] == "inst_stub"

        payload["instance_id"] = "inst_other"
        replaced = await client_a.post(
            "/api/federation/peers", json={"base_url": f"http://{STUB_HOST}"}
        )
        assert replaced.status_code == 409, replaced.text
        assert replaced.json()["code"] == "peer_identity_changed"
