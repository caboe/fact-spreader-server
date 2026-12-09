"""Web login, TOTP enrollment and recovery codes (IMPLEMENT Phase 5)."""

from __future__ import annotations

from typing import Any

import httpx
import pyotp
import pytest
from app.db.models import User
from app.services.auth import decrypt_totp_secret
from sqlalchemy import select as sql_select

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_totp_enrollment_then_login_requires_a_code_or_recovery_code(app: Any) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/auth/login",
            json={"email": "admin@test.invalid", "password": "correct-horse-battery-9"},
        )
        assert login.status_code == 200, login.text
        assert login.json()["totp_setup_required"] is True
        client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        setup = await client.post(
            "/api/auth/totp/setup", json={"password": "correct-horse-battery-9"}
        )
        assert setup.status_code == 200, setup.text
        secret = setup.json()["secret"]
        code = pyotp.TOTP(secret).now()
        confirm = await client.post(
            "/api/auth/totp/confirm",
            json={"code": code, "password": "correct-horse-battery-9"},
        )
        assert confirm.status_code == 200, confirm.text
        recovery = confirm.json()["recovery_codes"]
        assert len(recovery) == 8

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as fresh:
        missing = await fresh.post(
            "/api/auth/login",
            json={"email": "admin@test.invalid", "password": "correct-horse-battery-9"},
        )
        assert missing.status_code == 401
        assert missing.json()["code"] == "invalid_credentials"
        wrong = await fresh.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "correct-horse-battery-9",
                "totp_code": "000000",
            },
        )
        assert wrong.status_code == 401
        assert wrong.json()["code"] == "invalid_credentials"
        # A missing and a wrong TOTP code share one detail that also names the TOTP
        # factor, so a wrong code is not misreported as a password/email error and the
        # response still cannot tell a correct password from a wrong one (M2 oracle).
        assert missing.json()["detail"] == wrong.json()["detail"]
        assert "TOTP" in wrong.json()["detail"]
        code = pyotp.TOTP(secret).now()
        valid = await fresh.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "correct-horse-battery-9",
                "totp_code": code,
            },
        )
        assert valid.status_code == 200, valid.text

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as recovery_client:
        recovered = await recovery_client.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "correct-horse-battery-9",
                "totp_code": recovery[0],
            },
        )
        assert recovered.status_code == 200, recovered.text
        reused = await recovery_client.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "correct-horse-battery-9",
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
            json={"email": "admin@test.invalid", "password": "correct-horse-battery-9"},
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

        setup = await admin.post(
            "/api/auth/totp/setup", json={"password": "correct-horse-battery-9"}
        )
        secret = setup.json()["secret"]
        await admin.post(
            "/api/auth/totp/confirm",
            json={"code": pyotp.TOTP(secret).now(), "password": "correct-horse-battery-9"},
        )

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
                "password": "correct-horse-battery-9",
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
            json={"email": "admin@test.invalid", "password": "correct-horse-battery-9"},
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
            json={"email": "admin@test.invalid", "password": "correct-horse-battery-9"},
        )
        assert login.status_code == 200, login.text
        browser.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        setup = await browser.post(
            "/api/auth/totp/setup", json={"password": "correct-horse-battery-9"}
        )
        secret = setup.json()["secret"]
        await browser.post(
            "/api/auth/totp/confirm",
            json={"code": pyotp.TOTP(secret).now(), "password": "correct-horse-battery-9"},
        )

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
                "password": "correct-horse-battery-9",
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
            json={"email": "admin@test.invalid", "password": "correct-horse-battery-9"},
        )
        assert login.status_code == 200, login.text
        admin.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        setup = await admin.post(
            "/api/auth/totp/setup", json={"password": "correct-horse-battery-9"}
        )
        secret = setup.json()["secret"]
        await admin.post(
            "/api/auth/totp/confirm",
            json={"code": pyotp.TOTP(secret).now(), "password": "correct-horse-battery-9"},
        )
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


# --- Security audit regression tests (H3, H4, M2, M3, M4) ------------------------------


async def _enroll_totp(client: httpx.AsyncClient, password: str) -> str:
    setup = await client.post("/api/auth/totp/setup", json={"password": password})
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    confirm = await client.post(
        "/api/auth/totp/confirm",
        json={"code": pyotp.TOTP(secret).now(), "password": password},
    )
    assert confirm.status_code == 200, confirm.text
    return secret


async def _logged_in(
    app: Any, *, email: str, password: str, totp_code: str | None = None
) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://test")
    response = await client.post(
        "/api/auth/login",
        json={"email": email, "password": password, "totp_code": totp_code},
    )
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return client


@pytest.mark.asyncio
async def test_totp_enrollment_needs_a_session_and_reauthentication(app: Any) -> None:
    """H3: a device token, API key or stolen cookie alone cannot replace the second factor."""
    admin = await _logged_in(app, email="admin@test.invalid", password="correct-horse-battery-9")
    try:
        old_secret = await _enroll_totp(admin, "correct-horse-battery-9")

        # A device token and an API key must not start an enrollment.
        created = await admin.post("/v1/devices", json={"name": "attacker device"})
        assert created.status_code == 201, created.text
        device_token = created.json()["token"]
        key = await admin.post("/api/api-keys", json={"name": "attacker key"})
        assert key.status_code == 201, key.text
        api_key = key.json()["token"]
        for credential in (device_token, api_key):
            denied = await admin.post(
                "/api/auth/totp/setup",
                json={"password": "correct-horse-battery-9"},
                headers={"Authorization": f"Bearer {credential}"},
            )
            assert denied.status_code == 403
            assert denied.json()["code"] == "session_required"

        # Wrong password and a missing current code are both refused.
        wrong = await admin.post("/api/auth/totp/setup", json={"password": "wrong-password"})
        assert wrong.status_code == 401
        assert wrong.json()["code"] == "invalid_credentials"
        no_factor = await admin.post(
            "/api/auth/totp/setup", json={"password": "correct-horse-battery-9"}
        )
        assert no_factor.status_code == 401
        assert no_factor.json()["code"] == "invalid_totp"

        # A valid re-enrollment stages a new secret but leaves the active one working.
        current = pyotp.TOTP(old_secret).now()
        staged = await admin.post(
            "/api/auth/totp/setup",
            json={"password": "correct-horse-battery-9", "code": current},
        )
        assert staged.status_code == 200, staged.text
        new_secret = staged.json()["secret"]
        async with app.state.db.session_factory() as session:  # type: ignore[attr-defined]
            user = (
                await session.execute(sql_select(User).where(User.email == "admin@test.invalid"))
            ).scalar_one()
            assert user.totp_enabled is True
            assert user.totp_secret_enc is not None
            assert user.totp_pending_enc is not None

        confirm = await admin.post(
            "/api/auth/totp/confirm",
            json={
                "code": pyotp.TOTP(new_secret).now(),
                "password": "correct-horse-battery-9",
                "current_code": current,
            },
        )
        assert confirm.status_code == 200, confirm.text
    finally:
        await admin.aclose()

    # The old secret no longer opens a session; the new one does.
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as fresh:
        old_code = pyotp.TOTP(old_secret).at((int(__import__("time").time()) // 30 - 1) * 30)
        rejected = await fresh.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "correct-horse-battery-9",
                "totp_code": old_code,
            },
        )
        assert rejected.status_code == 401
        accepted = await fresh.post(
            "/api/auth/login",
            json={
                "email": "admin@test.invalid",
                "password": "correct-horse-battery-9",
                "totp_code": pyotp.TOTP(new_secret).now(),
            },
        )
        assert accepted.status_code == 200, accepted.text


@pytest.mark.asyncio
async def test_device_tokens_are_scoped_to_their_owner(app: Any) -> None:
    """H4: a normal user sees and revokes only their own devices; an operator sees all."""
    admin = await _logged_in(app, email="admin@test.invalid", password="correct-horse-battery-9")
    try:
        await _enroll_totp(admin, "correct-horse-battery-9")
        for address in ("alice@test.invalid", "bob@test.invalid"):
            created = await admin.post(
                "/v1/users",
                json={
                    "email": address,
                    "display_name": address,
                    "password": "member-password-1",
                    "roles": ["user"],
                },
            )
            assert created.status_code == 201, created.text

        alice = await _logged_in(app, email="alice@test.invalid", password="member-password-1")
        bob = await _logged_in(app, email="bob@test.invalid", password="member-password-1")
        try:
            alice_device = (await alice.post("/v1/devices", json={"name": "alice browser"})).json()[
                "device"
            ]
            bob_device = (await bob.post("/v1/devices", json={"name": "bob browser"})).json()[
                "device"
            ]
            alice_sees = await alice.get("/v1/devices")
            assert [row["id"] for row in alice_sees.json()] == [alice_device["id"]]
            denied = await alice.delete(f"/v1/devices/{bob_device['id']}")
            assert denied.status_code == 404

            # A device token may not mint another device.
            bob_token = (await bob.post("/v1/devices", json={"name": "second"})).json()["token"]
            escalation = await alice.post(
                "/v1/devices",
                json={"name": "greedy"},
                headers={"Authorization": f"Bearer {bob_token}"},
            )
            assert escalation.status_code == 403

            operator = await admin.get("/v1/devices")
            assert {row["id"] for row in operator.json()} >= {
                alice_device["id"],
                bob_device["id"],
            }
            revoked = await admin.delete(f"/v1/devices/{bob_device['id']}")
            assert revoked.status_code == 204
        finally:
            await alice.aclose()
            await bob.aclose()
    finally:
        await admin.aclose()


@pytest.mark.asyncio
async def test_device_minted_by_an_api_key_dies_with_the_key(app: Any) -> None:
    """M4: a bearer credential cannot create a device that outlives it."""
    admin = await _logged_in(app, email="admin@test.invalid", password="correct-horse-battery-9")
    try:
        admin_secret = await _enroll_totp(admin, "correct-horse-battery-9")
        key = await admin.post(
            "/api/api-keys",
            json={"name": "operator key", "permissions": ["devices:manage", "claims:submit"]},
        )
        assert key.status_code == 201, key.text
        key_token = key.json()["token"]
        key_id = key.json()["key"]["id"]
    finally:
        await admin.aclose()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {key_token}"},
    ) as bearer:
        created = await bearer.post(
            "/v1/devices", json={"name": "key-bound device", "permissions": ["claims:submit"]}
        )
        assert created.status_code == 201, created.text
        device_token = created.json()["token"]

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {device_token}"},
    ) as device_client:
        alive = await device_client.get("/v1/claims")
        assert alive.status_code == 200, alive.text

    admin = await _logged_in(
        app,
        email="admin@test.invalid",
        password="correct-horse-battery-9",
        totp_code=pyotp.TOTP(admin_secret).now(),
    )
    try:
        revoked = await admin.delete(f"/api/api-keys/{key_id}")
        assert revoked.status_code == 204
    finally:
        await admin.aclose()

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {device_token}"},
    ) as device_client:
        dead = await device_client.get("/v1/claims")
        assert dead.status_code == 401


@pytest.mark.asyncio
async def test_login_and_totp_attempts_are_rate_limited(app: Any) -> None:
    """M2: the unauthenticated auth surface has a brute-force budget and returns 429."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        statuses = []
        for _ in range(10):
            response = await client.post(
                "/api/auth/login",
                json={"email": "admin@test.invalid", "password": "definitely-wrong"},
            )
            statuses.append(response.status_code)
        assert 429 in statuses
        assert statuses[0] == 401
        limited = await client.post(
            "/api/auth/login",
            json={"email": "admin@test.invalid", "password": "definitely-wrong"},
        )
        assert limited.status_code == 429
        assert limited.json()["code"] == "rate_limited"
        assert "Retry-After" in limited.headers


@pytest.mark.asyncio
async def test_failed_logins_do_not_lock_out_a_correct_password(app: Any) -> None:
    """Retest regression: junk requests must not lock the account out."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for _ in range(8):
            wrong = await client.post(
                "/api/auth/login",
                json={"email": "admin@test.invalid", "password": "definitely-wrong"},
            )
            assert wrong.status_code == 401
        # The per-email budget is exhausted for failures, but a correct password from the
        # same IP still logs in (successful logins are not counted).
        correct = await client.post(
            "/api/auth/login",
            json={"email": "admin@test.invalid", "password": "correct-horse-battery-9"},
        )
        assert correct.status_code == 200, correct.text


@pytest.mark.asyncio
async def test_devices_manage_requires_totp_and_device_tokens_cannot_mint(app: Any) -> None:
    """Retest M4: no grandchild device token, and the operator permission is TOTP-gated."""
    admin = await _logged_in(app, email="admin@test.invalid", password="correct-horse-battery-9")
    try:
        # Before TOTP enrolment devices:manage is stripped from the session, so a token
        # requesting it is an escalation (the permission is TOTP-gated).
        blocked = await admin.post(
            "/v1/devices",
            json={"name": "operator device", "permissions": ["devices:manage", "claims:submit"]},
        )
        assert blocked.status_code == 403
        assert blocked.json()["code"] == "permission_denied"
        await _enroll_totp(admin, "correct-horse-battery-9")
        created = await admin.post(
            "/v1/devices",
            json={"name": "operator device", "permissions": ["devices:manage", "claims:submit"]},
        )
        assert created.status_code == 201, created.text
        device_token = created.json()["token"]
    finally:
        await admin.aclose()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {device_token}"},
    ) as device_client:
        grandchild = await device_client.post("/v1/devices", json={"name": "grandchild"})
        assert grandchild.status_code == 403
        assert grandchild.json()["code"] == "permission_denied"


@pytest.mark.asyncio
async def test_password_reset_cannot_target_a_higher_privileged_user_and_revokes_credentials(
    app: Any,
) -> None:
    """M3: users:manage cannot reset a higher-privileged account, and a reset kills keys."""
    admin = await _logged_in(app, email="admin@test.invalid", password="correct-horse-battery-9")
    try:
        admin_secret = await _enroll_totp(admin, "correct-horse-battery-9")
        created = await admin.post(
            "/v1/users",
            json={
                "email": "manager@test.invalid",
                "display_name": "Manager",
                "password": "purple-lantern-42x",
                "roles": ["user"],
                "permissions": ["users:manage"],
            },
        )
        assert created.status_code == 201, created.text
        manager_id = created.json()["id"]
        users = await admin.get("/v1/users")
        admin_id = next(
            row["id"] for row in users.json()["data"] if row["email"] == "admin@test.invalid"
        )
    finally:
        await admin.aclose()

    manager = await _logged_in(app, email="manager@test.invalid", password="purple-lantern-42x")
    try:
        manager_secret = await _enroll_totp(manager, "purple-lantern-42x")
    finally:
        await manager.aclose()

    manager = await _logged_in(
        app,
        email="manager@test.invalid",
        password="purple-lantern-42x",
        totp_code=pyotp.TOTP(manager_secret).now(),
    )
    try:
        denied = await manager.post(
            f"/v1/users/{admin_id}/password",
            json={"password": "attacker-password-1"},
        )
        assert denied.status_code == 403
        assert denied.json()["code"] == "permission_denied"
        # The manager's own account can be reset by the operator, and the reset revokes the
        # manager's API key too.
        own_key = await manager.post("/api/api-keys", json={"name": "manager key"})
        assert own_key.status_code == 201, own_key.text
        own_key_token = own_key.json()["token"]
    finally:
        await manager.aclose()

    admin = await _logged_in(
        app,
        email="admin@test.invalid",
        password="correct-horse-battery-9",
        totp_code=pyotp.TOTP(admin_secret).now(),
    )
    try:
        login = await admin.get("/api/auth/session")
        assert login.status_code == 200
        reset = await admin.post(
            f"/v1/users/{manager_id}/password",
            json={"password": "silver-lantern-42x"},
        )
        assert reset.status_code == 204, reset.text
        totp_reset = await admin.post(f"/v1/users/{manager_id}/totp/reset")
        assert totp_reset.status_code == 204, totp_reset.text
    finally:
        await admin.aclose()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {own_key_token}"},
    ) as key_client:
        dead = await key_client.get("/v1/claims")
        assert dead.status_code == 401

    fresh = await _logged_in(app, email="manager@test.invalid", password="silver-lantern-42x")
    try:
        session = await fresh.get("/api/auth/session")
        assert session.status_code == 200
        assert session.json()["totp_setup_required"] is True
    finally:
        await fresh.aclose()


async def _totp_secret(app: Any, email: str) -> str:
    async with app.state.db.session_factory() as session:  # type: ignore[attr-defined]
        user = (await session.execute(sql_select(User).where(User.email == email))).scalar_one()
        assert user.totp_secret_enc is not None
        return decrypt_totp_secret(app.state.settings, user.totp_secret_enc)
