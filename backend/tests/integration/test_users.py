# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-user permission editing: catalog, grants, denials and their guards (PROTOCOL §1.1).

The admin console mirrors these rules, but the server is the only authority. These tests
call the API directly so a UI regression cannot hide an authorisation bug.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.contracts.enums import PERMISSIONS, ROLE_TEMPLATES
from app.core.ids import new_id, utcnow
from app.core.security import hash_password
from app.db.models import AuditLog, User
from app.services.auth import (
    TOTP_REQUIRED_PERMISSIONS,
    create_api_key,
)
from sqlalchemy import select

pytestmark = pytest.mark.integration

PASSWORD = "correct-horse-battery-9"
ROLE_ORDER = ("admin", "editor", "researcher", "user")


async def _create_user(
    app: Any,
    *,
    roles: list[str] | None = None,
    permissions: list[str] | None = None,
    denied: list[str] | None = None,
) -> tuple[str, str]:
    async with app.state.db.session_factory() as session:
        user = User(
            id=new_id("usr"),
            email=f"target-{new_id('x').casefold()}@test.invalid",
            display_name="Target",
            password_hash=hash_password(PASSWORD),
            roles=roles or [],
            permissions=permissions or [],
            denied_permissions=denied or [],
            is_active=True,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(user)
        await session.commit()
        return user.id, user.email


async def _key_for(app: Any, user_id: str, permissions: list[str]) -> str:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        _key, plaintext = await create_api_key(
            session, user=user, name="users-test", permissions=permissions
        )
        await session.commit()
        return plaintext


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_permission_catalog_is_ordered_and_names_every_template(
    app: Any, client: Any
) -> None:
    response = await client.get("/v1/permissions")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert [entry["name"] for entry in data] == list(PERMISSIONS)
    for entry in data:
        expected_roles = [role for role in ROLE_ORDER if entry["name"] in ROLE_TEMPLATES[role]]
        assert entry["roles"] == expected_roles, entry["name"]
        assert entry["totp_required"] is (entry["name"] in TOTP_REQUIRED_PERMISSIONS)
    by_name = {entry["name"]: entry for entry in data}
    assert by_name["chat:use"]["roles"] == list(ROLE_ORDER)
    assert by_name["documents:review"]["roles"] == ["admin", "editor"]
    assert by_name["users:manage"]["roles"] == ["admin"]


@pytest.mark.asyncio
async def test_permission_catalog_needs_users_manage(app: Any) -> None:
    user_id, _email = await _create_user(app, roles=["user"])
    token = await _key_for(app, user_id, ["chat:use"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.get("/v1/permissions", headers=_auth(token))
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


@pytest.mark.asyncio
async def test_grants_and_denials_round_trip_and_clear(app: Any, client: Any) -> None:
    user_id, _email = await _create_user(app, roles=["researcher"])
    granted = await client.patch(
        f"/v1/users/{user_id}",
        json={
            "roles": ["researcher"],
            "permissions": ["documents:submit"],
            "denied_permissions": ["search:use"],
        },
    )
    assert granted.status_code == 200, granted.text
    body = granted.json()
    assert body["roles"] == ["researcher"]
    assert body["permissions"] == ["documents:submit"]
    assert body["denied_permissions"] == ["search:use"]
    assert "documents:submit" in body["effective_permissions"]
    assert "search:use" not in body["effective_permissions"]

    # An explicit grant on a role the account keeps is not a conflict; a role plus a denial
    # is the intended way to remove one right from a template.
    listed = await client.get("/v1/users")
    assert listed.status_code == 200
    target = next(entry for entry in listed.json()["data"] if entry["id"] == user_id)
    assert target["effective_permissions"] == body["effective_permissions"]

    cleared = await client.patch(
        f"/v1/users/{user_id}",
        json={"permissions": [], "denied_permissions": []},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["permissions"] == []
    assert cleared.json()["denied_permissions"] == []
    assert set(cleared.json()["effective_permissions"]) == set(ROLE_TEMPLATES["researcher"])


@pytest.mark.asyncio
async def test_a_delegated_manager_cannot_grant_or_deny_a_permission_they_lack(app: Any) -> None:
    manager_id, _email = await _create_user(app, permissions=["users:manage"])
    target_id, _target_email = await _create_user(app)
    token = await _key_for(app, manager_id, ["users:manage"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        granted = await http.patch(
            f"/v1/users/{target_id}",
            headers=_auth(token),
            json={"permissions": ["config:manage"]},
        )
        assert granted.status_code == 403
        assert granted.json()["code"] == "permission_denied"
        assert "grant" in granted.json()["detail"]
        denied = await http.patch(
            f"/v1/users/{target_id}",
            headers=_auth(token),
            json={"denied_permissions": ["config:manage"]},
        )
        assert denied.status_code == 403
        assert denied.json()["code"] == "permission_denied"
        assert "denial" in denied.json()["detail"]


@pytest.mark.asyncio
async def test_an_unchanged_foreign_denial_does_not_block_a_limit_edit(app: Any) -> None:
    manager_id, _email = await _create_user(app, permissions=["users:manage"])
    target_id, _target_email = await _create_user(app, denied=["config:manage"])
    token = await _key_for(app, manager_id, ["users:manage"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        # The denial predates this manager and stays in force; changing only the limit must
        # not be refused just because the manager does not hold the denied right.
        response = await http.patch(
            f"/v1/users/{target_id}",
            headers=_auth(token),
            json={"denied_permissions": ["config:manage"], "text_chars": 4000},
        )
        assert response.status_code == 200, response.text
        assert response.json()["denied_permissions"] == ["config:manage"]
        assert response.json()["text_chars"] == 4000

        # Removing that same denial would widen the account beyond the manager's own rights.
        widened = await http.patch(
            f"/v1/users/{target_id}",
            headers=_auth(token),
            json={"denied_permissions": []},
        )
        assert widened.status_code == 403
        assert widened.json()["code"] == "permission_denied"


@pytest.mark.asyncio
async def test_a_delegated_manager_cannot_edit_an_account_with_rights_they_lack(app: Any) -> None:
    manager_id, _email = await _create_user(app, permissions=["users:manage"])
    target_id, _target_email = await _create_user(app, permissions=["usage:read"])
    token = await _key_for(app, manager_id, ["users:manage"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.patch(
            f"/v1/users/{target_id}",
            headers=_auth(token),
            json={"display_name": "Renamed"},
        )
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


@pytest.mark.asyncio
async def test_the_last_active_admin_cannot_be_stripped_by_a_denial(client: Any) -> None:
    users = await client.get("/v1/users")
    assert users.status_code == 200, users.text
    admin = next(entry for entry in users.json()["data"] if entry["email"] == "admin@test.invalid")
    assert admin["roles"] == ["admin"]
    # The bootstrap admin carries every permission as an explicit grant. Removing one from
    # the grant list and denying it is the same complete state the console sends; granting
    # and denying the same right in one request would be the 422 conflict, not this guard.
    grants = [permission for permission in admin["permissions"] if permission != "search:use"]
    response = await client.patch(
        f"/v1/users/{admin['id']}",
        json={"permissions": grants, "denied_permissions": ["search:use"]},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "last_admin"


@pytest.mark.asyncio
async def test_a_permission_cannot_be_granted_and_denied(app: Any, client: Any) -> None:
    user_id, _email = await _create_user(app, permissions=[])
    response = await client.patch(
        f"/v1/users/{user_id}",
        json={
            "permissions": ["search:use"],
            "denied_permissions": ["search:use"],
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "conflicting_permission"


@pytest.mark.asyncio
async def test_the_audit_row_records_roles_grants_and_denials(app: Any, client: Any) -> None:
    user_id, _email = await _create_user(app, roles=["researcher"])
    response = await client.patch(
        f"/v1/users/{user_id}",
        json={
            "roles": ["editor"],
            "permissions": ["documents:submit"],
            "denied_permissions": ["quality:read"],
        },
    )
    assert response.status_code == 200, response.text
    async with app.state.db.session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(AuditLog)
                    .where(AuditLog.action == "user_updated", AuditLog.object_id == user_id)
                    .order_by(AuditLog.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 1
    assert rows[0].detail == {
        "roles": ["editor"],
        "permissions": ["documents:submit"],
        "denied_permissions": ["quality:read"],
        "direct_index_allowed": False,
        "previous_direct_index_allowed": False,
        "direct_index_allowed_by": None,
        "direct_index_allowed_at": None,
    }


@pytest.mark.asyncio
async def test_a_denial_applies_to_an_existing_session_on_the_next_request(
    app: Any, client: Any
) -> None:
    user_id, email = await _create_user(app, roles=["user"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as browser:
        login = await browser.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert login.status_code == 200, login.text
        browser.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        before = await browser.get("/v1/models")
        assert before.status_code == 200, before.text

        denied = await client.patch(
            f"/v1/users/{user_id}", json={"denied_permissions": ["claims:submit"]}
        )
        assert denied.status_code == 200, denied.text
        assert "claims:submit" not in denied.json()["effective_permissions"]

        # Same cookie, no new sign-in: the permission set is recomputed on every request.
        after = await browser.get("/v1/models")
        assert after.status_code == 403
        assert after.json()["error"]["code"] == "permission_denied"


@pytest.mark.asyncio
async def test_a_direct_index_grant_and_revocation_record_who_and_when(
    app: Any, client: Any, settings: Any
) -> None:
    from app.db.models import User

    user_id, _email = await _create_user(app, roles=["user"])
    async with app.state.db.session_factory() as session:
        admin_id = str(
            (
                await session.execute(
                    select(User.id).where(User.email == settings.bootstrap_admin_email)
                )
            ).scalar_one()
        )
    granted = await client.patch(f"/v1/users/{user_id}", json={"direct_index_allowed": True})
    assert granted.status_code == 200, granted.text
    body = granted.json()
    assert body["direct_index_allowed"] is True
    assert body["direct_index_allowed_by"] == admin_id
    assert body["direct_index_allowed_at"] is not None

    async with app.state.db.session_factory() as session:
        grant_audit = (
            await session.execute(
                select(AuditLog)
                .where(AuditLog.action == "user_updated", AuditLog.object_id == user_id)
                .order_by(AuditLog.created_at.desc())
            )
        ).scalar_one()
    assert grant_audit.detail["direct_index_allowed"] is True
    assert grant_audit.detail["previous_direct_index_allowed"] is False
    assert grant_audit.detail["direct_index_allowed_by"] == admin_id
    assert grant_audit.detail["direct_index_allowed_at"] is not None

    revoked = await client.patch(f"/v1/users/{user_id}", json={"direct_index_allowed": False})
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["direct_index_allowed"] is False
    assert revoked.json()["direct_index_allowed_at"] != body["direct_index_allowed_at"]
    async with app.state.db.session_factory() as session:
        revoke_audit = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.action == "user_updated",
                    AuditLog.object_id == user_id,
                    AuditLog.detail["previous_direct_index_allowed"].astext == "true",
                )
            )
        ).scalar_one()
    assert revoke_audit.detail["previous_direct_index_allowed"] is True
    assert revoke_audit.detail["direct_index_allowed"] is False


@pytest.mark.asyncio
async def test_a_delegated_manager_may_keep_an_enabled_flag_but_not_change_it(
    app: Any, client: Any
) -> None:
    from app.db.models import User

    # No role template: the delegated manager must be able to manage this account.
    user_id, _email = await _create_user(app)
    enabled = await client.patch(f"/v1/users/{user_id}", json={"direct_index_allowed": True})
    assert enabled.status_code == 200, enabled.text

    manager_id, _manager_email = await _create_user(app, permissions=["users:manage"])
    manager_key = await _key_for(app, manager_id, ["users:manage"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as manager:
        unchanged = await manager.patch(
            f"/v1/users/{user_id}",
            json={"display_name": "Renamed", "direct_index_allowed": True},
            headers=_auth(manager_key),
        )
        assert unchanged.status_code == 200, unchanged.text
        assert unchanged.json()["display_name"] == "Renamed"
        assert unchanged.json()["direct_index_allowed"] is True

        changed = await manager.patch(
            f"/v1/users/{user_id}",
            json={"direct_index_allowed": False},
            headers=_auth(manager_key),
        )
        assert changed.status_code == 403
        assert changed.json()["code"] == "permission_denied"

    async with app.state.db.session_factory() as session:
        target = await session.get(User, user_id)
        assert target is not None
        assert target.direct_index_allowed is True
