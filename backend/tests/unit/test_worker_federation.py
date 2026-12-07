"""The worker must give a federation sync a LightRAG client.

The 0.2.0 gate run withdrew an imported document that had already been indexed. The worker
called the sync job without a client, so the tombstone was refused with
``index_removal_unavailable`` and retried. The sync path itself was covered; the wiring that
supplies the client was not. This test pins that wiring.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from app import worker


async def test_a_federation_sync_job_receives_a_lightrag_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}
    fake_client = object()

    def fake_lightrag(settings: Any) -> Any:
        seen["settings"] = settings
        return fake_client

    async def fake_run(
        session: Any,
        *,
        settings: Any,
        transport: Any,
        job: Any,
        lightrag: Any,
    ) -> None:
        seen.update(session=session, transport=transport, job=job, lightrag=lightrag)

    monkeypatch.setattr(worker, "LightRAGClient", fake_lightrag)
    monkeypatch.setattr(worker, "run_federation_sync_job", fake_run)
    settings = SimpleNamespace(name="test")
    job = SimpleNamespace(id="job_test")

    await worker._run_federation_sync(None, settings, job)  # type: ignore[arg-type]

    assert seen["settings"] is settings
    assert seen["session"] is None
    assert seen["transport"] is None
    assert seen["job"] is job
    assert seen["lightrag"] is fake_client
