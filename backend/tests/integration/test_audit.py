# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audit log read surface for config managers (IMPLEMENT Phase 8)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from app.core.ids import new_id, utcnow
from app.db.models import AuditLog

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_audit_entries_are_filtered_paginated_and_redacted(app: Any, client: Any) -> None:
    now = utcnow()
    async with app.state.db.session_factory() as session:
        session.add_all(
            [
                AuditLog(
                    id=new_id("aud"),
                    actor_id="usr_admin",
                    actor_type="user",
                    action="document_rejected",
                    object_type="document",
                    object_id="doc_1",
                    detail={"reason": "duplicate", "key_prefix": "fc_live_abc"},
                    created_at=now - timedelta(minutes=2),
                ),
                AuditLog(
                    id=new_id("aud"),
                    actor_id=None,
                    actor_type="system",
                    action="retention_run",
                    object_type="retention",
                    object_id=None,
                    detail={"dry_run": True, "secret": "must-not-leak"},
                    created_at=now - timedelta(minutes=1),
                ),
                AuditLog(
                    id=new_id("aud"),
                    actor_id="usr_admin",
                    actor_type="user",
                    action="api_key_created",
                    object_type="api_key",
                    object_id="key_1",
                    detail={
                        "key_prefix": "fc_live_def",
                        "nested": {"token": "must-not-leak", "reason": "ok"},
                    },
                    created_at=now,
                ),
            ]
        )
        await session.commit()

    page = await client.get("/v1/config/audit?limit=2")
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["total"] == 3
    assert body["limit"] == 2
    assert len(body["items"]) == 2
    assert body["items"][0]["action"] == "api_key_created"
    assert body["items"][1]["action"] == "retention_run"
    assert "secret" not in body["items"][1]["detail"]
    assert body["items"][0]["detail"]["key_prefix"] == "fc_live_def"
    assert "token" not in body["items"][0]["detail"]["nested"]
    assert body["items"][0]["detail"]["nested"]["reason"] == "ok"

    filtered = await client.get("/v1/config/audit?action=retention")
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["action"] == "retention_run"

    by_actor = await client.get("/v1/config/audit?actor_id=usr_admin")
    assert by_actor.status_code == 200
    assert by_actor.json()["total"] == 2

    by_object = await client.get("/v1/config/audit?object_type=api_key")
    assert by_object.status_code == 200
    assert by_object.json()["total"] == 1

    paged = await client.get("/v1/config/audit?limit=1&offset=1")
    assert paged.status_code == 200
    assert paged.json()["offset"] == 1
    assert paged.json()["items"][0]["action"] == "retention_run"

    limited = await client.get("/v1/config/audit?limit=500")
    assert limited.status_code == 422


@pytest.mark.asyncio
async def test_audit_export_is_filtered_and_csv_safe(app: Any, client: Any) -> None:
    now = utcnow()
    async with app.state.db.session_factory() as session:
        session.add(
            AuditLog(
                id=new_id("aud"),
                actor_id="usr_admin",
                actor_type="user",
                action="document_rejected",
                object_type="document",
                object_id="=doc_formula",
                detail={"reason": "=1+1", "secret": "nope"},
                created_at=now,
            )
        )
        await session.commit()

    csv_response = await client.get("/v1/config/audit/export?format=csv&limit=10")
    assert csv_response.status_code == 200, csv_response.text
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert "attachment; filename=" in csv_response.headers["content-disposition"]
    text = csv_response.text
    assert "created_at,action,actor_id,actor_type,object_type,object_id,detail" in text
    assert "document_rejected" in text
    assert "'=doc_formula" in text
    assert "nope" not in text

    json_response = await client.get("/v1/config/audit/export?format=json&limit=10")
    assert json_response.status_code == 200, json_response.text
    payload = json_response.json()
    assert payload["total"] == 1
    assert payload["truncated"] is False
    assert payload["items"][0]["detail"]["reason"] == "=1+1"
    assert "secret" not in payload["items"][0]["detail"]

    recent = (now - timedelta(minutes=1)).isoformat()
    filtered = await client.get(
        "/v1/config/audit",
        params={"since": recent, "action": "document_rejected"},
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1

    capped = await client.get("/v1/config/audit/export?format=json&limit=1")
    assert capped.status_code == 200
    assert capped.headers["x-fs-export-truncated"] == "false"
