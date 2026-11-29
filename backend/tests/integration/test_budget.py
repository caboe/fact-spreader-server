"""Budgets: paid calls stop at the monthly ceiling, free embeddings still serve cache."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, ClassVar

import httpx
import pytest
from app.api.internal import llm as gateway
from app.db.models import Instance
from sqlalchemy import select

pytestmark = pytest.mark.integration


class _FreeTransport:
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
        _FreeTransport.calls.append(url)
        if url.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"embedding": [0.1] * 1024}]})
        return httpx.Response(
            200,
            json={
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )


@pytest.mark.asyncio
async def test_exhausted_budget_returns_429_but_zero_cost_embeddings_still_run(
    app: Any, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with app.state.db.session_factory() as session:
        instance = (await session.execute(select(Instance).limit(1))).scalar_one()
        instance.monthly_budget_usd = Decimal("0.000000")
        await session.commit()
    monkeypatch.setattr(gateway, "OutboundHTTP", _FreeTransport)
    headers = {
        "Authorization": f"Bearer {app.state.settings.internal_llm_key.get_secret_value()}",
        "X-FS-Consumer": "pipeline",
        "X-FS-Data-Classes": "user_input",
        "X-FS-Purpose": "query",
    }
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as internal:
        _FreeTransport.calls = []
        paid = await internal.post(
            "/internal/llm/v1/chat/completions",
            headers=headers,
            json={"model": "fs-chat", "messages": [{"role": "user", "content": "hello"}]},
        )
        assert paid.status_code == 429, paid.text
        assert paid.json()["error"]["code"] == "budget_exceeded"
        assert "Retry-After" in paid.headers
        assert _FreeTransport.calls == []

        # The semantic cache embeds the claim with the local, zero-cost model. That must
        # keep working when the paid budget is exhausted, or cache hits would disappear.
        embedding_headers = {**headers, "X-FS-Purpose": "semantic_cache"}
        free = await internal.post(
            "/internal/llm/v1/embeddings",
            headers=embedding_headers,
            json={"model": "fs-embedding", "input": "hello"},
        )
        assert free.status_code == 200, free.text
        assert _FreeTransport.calls and _FreeTransport.calls[0].endswith("/embeddings")

        # A role budget blocks only that role: the paid chat role is stopped, the free
        # embedding role still serves the semantic cache.
        await client.put("/v1/config/budgets", json={"roles": {"fs-chat": 0}})
        role_blocked = await internal.post(
            "/internal/llm/v1/chat/completions",
            headers=headers,
            json={"model": "fs-chat", "messages": [{"role": "user", "content": "hello"}]},
        )
        assert role_blocked.status_code == 429
        assert role_blocked.json()["error"]["code"] == "budget_exceeded"
        still_free = await internal.post(
            "/internal/llm/v1/embeddings",
            headers=embedding_headers,
            json={"model": "fs-embedding", "input": "hello"},
        )
        assert still_free.status_code == 200
        await client.put("/v1/config/budgets", json={"roles": {}})
    async with app.state.db.session_factory() as session:
        instance = (await session.execute(select(Instance).limit(1))).scalar_one()
        instance.monthly_budget_usd = Decimal("15.000000")
        await session.commit()


@pytest.mark.asyncio
async def test_an_api_key_budget_blocks_only_that_key_and_usage_is_attributed(
    app: Any, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.ids import new_id, utcnow
    from app.db.models import UsageEvent, User
    from app.services.auth import create_api_key

    async with app.state.db.session_factory() as session:
        admin = (
            await session.execute(select(User).where(User.email == "admin@test.invalid"))
        ).scalar_one()
        tight, _ = await create_api_key(
            session,
            user=admin,
            name="tight key",
            llm_budget_usd=Decimal("0.001"),
        )
        open_key, _ = await create_api_key(session, user=admin, name="open key")
        await session.commit()
        tight_key_id = tight.id
        open_key_id = open_key.id

    async with app.state.db.session_factory() as session:
        session.add(
            UsageEvent(
                id=new_id("evt"),
                request_id=None,
                user_id=None,
                api_key_id=tight_key_id,
                consumer="pipeline",
                role="fs-chat",
                provider="deepseek",
                model="deepseek-chat",
                tokens_in=100,
                tokens_out=10,
                cost_usd=Decimal("0.01"),
                cost_estimated=False,
                latency_ms=10,
                status=200,
                data_classes=[],
                created_at=utcnow(),
            )
        )
        await session.commit()

    monkeypatch.setattr(gateway, "OutboundHTTP", _FreeTransport)
    headers = {
        "Authorization": f"Bearer {app.state.settings.internal_llm_key.get_secret_value()}",
        "X-FS-Consumer": "pipeline",
        "X-FS-Data-Classes": "user_input",
        "X-FS-Purpose": "query",
    }
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as internal:
        _FreeTransport.calls = []
        blocked = await internal.post(
            "/internal/llm/v1/chat/completions",
            headers={**headers, "X-FS-Api-Key-Id": tight_key_id},
            json={"model": "fs-chat", "messages": [{"role": "user", "content": "hello"}]},
        )
        assert blocked.status_code == 429, blocked.text
        assert blocked.json()["error"]["code"] == "budget_exceeded"
        assert _FreeTransport.calls == []

        allowed = await internal.post(
            "/internal/llm/v1/chat/completions",
            headers={**headers, "X-FS-Api-Key-Id": open_key_id},
            json={"model": "fs-chat", "messages": [{"role": "user", "content": "hello"}]},
        )
        assert allowed.status_code == 200, allowed.text

    async with app.state.db.session_factory() as session:
        attributed = (
            (await session.execute(select(UsageEvent).where(UsageEvent.api_key_id == open_key_id)))
            .scalars()
            .all()
        )
    assert len(attributed) == 1
    assert attributed[0].cost_usd > 0
