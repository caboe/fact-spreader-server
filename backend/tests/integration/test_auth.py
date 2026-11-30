"""Web login, TOTP enrollment and recovery codes (IMPLEMENT Phase 5)."""

from __future__ import annotations

from typing import Any

import httpx
import pyotp
import pytest

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_totp_enrollment_then_login_requires_a_code_or_recovery_code(app: Any) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/auth/login",
            json={"email": "admin@test.invalid", "password": "test-admin-password"},
        )
        assert login.status_code == 200, login.text
        assert login.json()["totp_setup_required"] is True
        client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        setup = await client.post("/api/auth/totp/setup")
        assert setup.status_code == 200, setup.text
        secret = setup.json()["secret"]
        code = pyotp.TOTP(secret).now()
        confirm = await client.post("/api/auth/totp/confirm", json={"code": code})
        assert confirm.status_code == 200, confirm.text
        recovery = confirm.json()["recovery_codes"]
        assert len(recovery) == 8

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as fresh:
        missing = await fresh.post(
            "/api/auth/login",
            json={"email": "admin@test.invalid", "password": "test-admin-password"},
        )
        assert missing.status_code == 403
        assert missing.json()["code"] == "totp_required"
        wrong = await fresh.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "test-admin-password",
                "totp_code": "000000",
            },
        )
        assert wrong.status_code == 401
        assert wrong.json()["code"] == "invalid_totp"
        code = pyotp.TOTP(secret).now()
        valid = await fresh.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "test-admin-password",
                "totp_code": code,
            },
        )
        assert valid.status_code == 200, valid.text

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as recovery_client:
        recovered = await recovery_client.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "test-admin-password",
                "totp_code": recovery[0],
            },
        )
        assert recovered.status_code == 200, recovered.text
        reused = await recovery_client.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "test-admin-password",
                "totp_code": recovery[0],
            },
        )
        assert reused.status_code == 401


@pytest.mark.asyncio
async def test_privileged_permissions_require_totp_and_password_reset_ends_sessions(
    app: Any,
) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as admin:
        login = await admin.post(
            "/api/auth/login",
            json={"email": "admin@test.invalid", "password": "test-admin-password"},
        )
        assert login.status_code == 200
        assert login.json()["totp_setup_required"] is True
        assert "users:manage" not in login.json()["user"]["permissions"]
        admin.headers["X-CSRF-Token"] = login.json()["csrf_token"]

        blocked = await admin.post(
            "/v1/users",
            json={
                "email": "blocked@test.invalid",
                "display_name": "Blocked",
                "password": "editor-password-1",
                "roles": ["user"],
            },
        )
        assert blocked.status_code == 403
        assert blocked.json()["code"] == "totp_setup_required"

        setup = await admin.post("/api/auth/totp/setup")
        secret = setup.json()["secret"]
        await admin.post("/api/auth/totp/confirm", json={"code": pyotp.TOTP(secret).now()})

        created = await admin.post(
            "/v1/users",
            json={
                "email": "member@test.invalid",
                "display_name": "Editor",
                "password": "editor-password-1",
                "roles": ["user"],
            },
        )
        assert created.status_code == 201, created.text
        editor_id = created.json()["id"]

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as editor:
        login = await editor.post(
            "/api/auth/login",
            json={"email": "member@test.invalid", "password": "editor-password-1"},
        )
        assert login.status_code == 200
        assert login.json()["totp_setup_required"] is False
        claims = await editor.get("/v1/claims")
        assert claims.status_code == 200
        denied = await editor.get("/v1/users")
        assert denied.status_code == 403
        assert denied.json()["code"] == "permission_denied"

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as admin:
        login = await admin.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "test-admin-password",
                "totp_code": pyotp.TOTP(secret).now(),
            },
        )
        assert login.status_code == 200
        admin.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        reset = await admin.post(
            f"/v1/users/{editor_id}/password",
            json={"password": "fresh-editor-secret-9"},
        )
        assert reset.status_code == 204, reset.text

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as editor:
        old_session = await editor.get("/v1/claims")
        assert old_session.status_code == 401
        old_password = await editor.post(
            "/api/auth/login",
            json={"email": "member@test.invalid", "password": "editor-password-1"},
        )
        assert old_password.status_code == 401
        new_password = await editor.post(
            "/api/auth/login",
            json={"email": "member@test.invalid", "password": "fresh-editor-secret-9"},
        )
        assert new_password.status_code == 200


@pytest.mark.asyncio
async def test_the_session_endpoint_returns_the_csrf_token_after_a_reload(app: Any) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as browser:
        anonymous = await browser.get("/api/auth/session")
        assert anonymous.status_code == 401
        login = await browser.post(
            "/api/auth/login",
            json={"email": "admin@test.invalid", "password": "test-admin-password"},
        )
        assert login.status_code == 200
        session = await browser.get("/api/auth/session")
        assert session.status_code == 200, session.text
        body = session.json()
        assert body["user"]["email"] == "admin@test.invalid"
        assert body["csrf_token"] == login.json()["csrf_token"]
        assert body["totp_setup_required"] is True
        assert "users:manage" not in body["user"]["permissions"]


@pytest.mark.asyncio
async def test_api_keys_are_shown_once_scoped_to_the_owner_and_revocable(app: Any) -> None:
    """An API key is session-only to create, never echoed in lists and dies on revoke."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as browser:
        login = await browser.post(
            "/api/auth/login",
            json={"email": "admin@test.invalid", "password": "test-admin-password"},
        )
        assert login.status_code == 200, login.text
        browser.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        setup = await browser.post("/api/auth/totp/setup")
        secret = setup.json()["secret"]
        await browser.post("/api/auth/totp/confirm", json={"code": pyotp.TOTP(secret).now()})

        created = await browser.post(
            "/api/api-keys",
            json={
                "name": "CI key",
                "permissions": ["claims:submit"],
                "requests_per_day": 25,
                "llm_budget_usd": 2.5,
            },
        )
        assert created.status_code == 201, created.text
        body = created.json()
        token = body["token"]
        key_id = body["key"]["id"]
        assert token.startswith("fc_live_")
        assert body["key"]["key_prefix"] == token[: len(body["key"]["key_prefix"])]
        assert body["key"]["permissions"] == ["claims:submit"]
        assert body["key"]["requests_per_day"] == 25
        assert body["key"]["llm_budget_usd"] == 2.5

        from decimal import Decimal

        from app.core.ids import new_id, utcnow
        from app.db.models import UsageEvent, User
        from sqlalchemy import select as sql_select

        async with app.state.db.session_factory() as session:
            user = (
                await session.execute(sql_select(User).where(User.email == "admin@test.invalid"))
            ).scalar_one()
            session.add(
                UsageEvent(
                    id=new_id("evt"),
                    request_id=None,
                    user_id=user.id,
                    api_key_id=key_id,
                    consumer="pipeline",
                    role="fs-chat",
                    provider="deepseek",
                    model="deepseek-chat",
                    tokens_in=100,
                    tokens_out=10,
                    cost_usd=Decimal("0.5"),
                    cost_estimated=False,
                    latency_ms=10,
                    status=200,
                    data_classes=[],
                    created_at=utcnow(),
                )
            )
            await session.commit()

        listed = await browser.get("/api/api-keys")
        assert listed.status_code == 200, listed.text
        rows = listed.json()
        assert [row["id"] for row in rows] == [key_id]
        assert "token" not in rows[0]
        assert "key_hash" not in rows[0]
        assert rows[0]["spent_usd"] == 0.5
        assert rows[0]["remaining_usd"] == 2.0

        past = await browser.post(
            "/api/api-keys",
            json={
                "name": "Expired key",
                "permissions": ["claims:submit"],
                "expires_at": "2020-01-01T00:00:00Z",
            },
        )
        assert past.status_code == 422
        assert past.json()["code"] == "invalid_expiry"

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as key_client:
        authenticated = await key_client.get("/api/me")
        assert authenticated.status_code == 200, authenticated.text
        assert authenticated.json()["via"] == "api_key"
        cannot_manage = await key_client.post("/api/api-keys", json={"name": "successor"})
        assert cannot_manage.status_code == 403
        assert cannot_manage.json()["code"] == "session_required"

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as browser:
        login = await browser.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "test-admin-password",
                "totp_code": pyotp.TOTP(secret).now(),
            },
        )
        assert login.status_code == 200, login.text
        browser.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        after_use = await browser.get("/api/api-keys")
        assert after_use.status_code == 200, after_use.text
        assert after_use.json()[0]["last_used_at"] is not None
        revoked = await browser.delete(f"/api/api-keys/{key_id}")
        assert revoked.status_code == 204, revoked.text

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as revoked_client:
        after = await revoked_client.get("/api/me")
        assert after.status_code == 401


@pytest.mark.asyncio
async def test_an_api_key_cannot_exceed_its_owner(app: Any) -> None:
    """A limited user cannot mint a key with a permission the user does not hold."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as admin:
        login = await admin.post(
            "/api/auth/login",
            json={"email": "admin@test.invalid", "password": "test-admin-password"},
        )
        assert login.status_code == 200, login.text
        admin.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        setup = await admin.post("/api/auth/totp/setup")
        secret = setup.json()["secret"]
        await admin.post("/api/auth/totp/confirm", json={"code": pyotp.TOTP(secret).now()})
        created_user = await admin.post(
            "/v1/users",
            json={
                "email": "key-member@test.invalid",
                "display_name": "Key member",
                "password": "member-password-1",
                "roles": ["user"],
            },
        )
        assert created_user.status_code == 201, created_user.text

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as member:
        login = await member.post(
            "/api/auth/login",
            json={"email": "key-member@test.invalid", "password": "member-password-1"},
        )
        assert login.status_code == 200, login.text
        member.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        escalation = await member.post(
            "/api/api-keys",
            json={"name": "Too broad", "permissions": ["config:manage"]},
        )
        assert escalation.status_code == 403
        assert escalation.json()["code"] == "permission_denied"
        unknown = await member.post(
            "/api/api-keys",
            json={"name": "Unknown", "permissions": ["not:a-permission"]},
        )
        assert unknown.status_code == 422
        assert unknown.json()["code"] == "unknown_permission"
        own = await member.post("/api/api-keys", json={"name": "Own key"})
        assert own.status_code == 201, own.text
        assert "config:manage" not in own.json()["key"]["permissions"]
        assert set(own.json()["key"]["permissions"]) <= set(login.json()["user"]["permissions"])
