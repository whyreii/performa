"""Authentication, authorization, session, and credential tests."""
from __future__ import annotations

import pytest

from backend.auth import verify_password
from datetime import datetime, timedelta, timezone
from backend.tests.helpers import (
    DEFAULT_PASSWORD,
    EMPLOYER_EMAIL,
    SUPERVISOR_EMAIL,
    login_user,
)


@pytest.mark.asyncio
async def test_health_reports_database(client):
    """Health check endpoint verifies active database connectivity."""
    response = await client.get("/health")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "healthy"
    assert data["database"] == "ok"
    # Whether a Gemini key reached this process — never the key itself.
    assert data["ai"] in ("configured", "not_configured")
    # Conftest forces EMAIL_PROVIDER=log, so the probe must report that rather
    # than pretending mail is configured.
    assert data["email"] == "log"


@pytest.mark.asyncio
async def test_cookie_auth_and_logout(client):
    """Login issues an httpOnly cookie, which authenticates requests and is cleared by logout."""
    login_resp = await client.post(
        "/api/auth/login",
        data={"username": EMPLOYER_EMAIL, "password": DEFAULT_PASSWORD},
    )
    assert login_resp.status_code == 200, login_resp.text
    assert "access_token" in login_resp.cookies

    me_resp = await client.get("/api/auth/me")
    assert me_resp.status_code == 200, me_resp.text
    assert me_resp.json()["email"] == EMPLOYER_EMAIL

    logout_resp = await client.post("/api/auth/logout")
    assert logout_resp.status_code == 200, logout_resp.text

    after_resp = await client.get("/api/auth/me")
    assert after_resp.status_code == 401, after_resp.text


@pytest.mark.asyncio
async def test_login_without_remember_me_sets_a_session_cookie(client):
    """Unchecked 'Remember me' gives a browser-session cookie (no Max-Age)."""
    resp = await client.post(
        "/api/auth/login",
        data={"username": EMPLOYER_EMAIL, "password": DEFAULT_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    set_cookie = resp.headers["set-cookie"].lower()
    assert "access_token=" in set_cookie
    assert "max-age" not in set_cookie


@pytest.mark.asyncio
async def test_login_with_remember_me_sets_a_persistent_cookie(client):
    """Checked 'Remember me' keeps the persistent cookie with the token lifetime."""
    resp = await client.post(
        "/api/auth/login",
        data={
            "username": EMPLOYER_EMAIL,
            "password": DEFAULT_PASSWORD,
            "remember_me": "true",
        },
    )
    assert resp.status_code == 200, resp.text
    set_cookie = resp.headers["set-cookie"].lower()
    assert "max-age=" in set_cookie


@pytest.mark.asyncio
async def test_change_password_flow(client):
    """Users can update their password, which invalidates the old credentials."""
    login_resp = await client.post(
        "/api/auth/login",
        data={"username": SUPERVISOR_EMAIL, "password": DEFAULT_PASSWORD},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    wrong_old = await client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "WrongPassword!", "new_password": "NewPassword123!"},
    )
    assert wrong_old.status_code == 400

    too_short = await client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": DEFAULT_PASSWORD, "new_password": "short"},
    )
    assert too_short.status_code == 422

    success = await client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": DEFAULT_PASSWORD, "new_password": "NewPassword123!"},
    )
    assert success.status_code == 200

    old_login = await client.post(
        "/api/auth/login",
        data={"username": SUPERVISOR_EMAIL, "password": DEFAULT_PASSWORD},
    )
    assert old_login.status_code == 401

    new_login = await client.post(
        "/api/auth/login",
        data={"username": SUPERVISOR_EMAIL, "password": "NewPassword123!"},
    )
    assert new_login.status_code == 200


@pytest.mark.asyncio
async def test_profile_self_update(client):
    """A user can update their full_name on /api/auth/me."""
    supervisor = await login_user(client, SUPERVISOR_EMAIL)
    update_resp = await client.patch(
        "/api/auth/me",
        headers=supervisor,
        json={"full_name": "Supervisor Juan Updated"},
    )
    assert update_resp.status_code == 200, update_resp.text
    assert update_resp.json()["full_name"] == "Supervisor Juan Updated"

    me = await client.get("/api/auth/me", headers=supervisor)
    assert me.status_code == 200
    assert me.json()["full_name"] == "Supervisor Juan Updated"


def _capture_verify(monkeypatch, sent):
    async def _fake(to_email, full_name, verify_link, ttl_hours):
        sent["to"] = to_email
        sent["link"] = verify_link
        return True

    monkeypatch.setattr("backend.routers.auth.send_verification_email", _fake)


@pytest.mark.asyncio
async def test_register_provisions_tenant_and_requires_verification(client, monkeypatch):
    """Self-registration creates the tenant; the account signs in only after verification."""
    sent: dict = {}
    _capture_verify(monkeypatch, sent)

    resp = await client.post(
        "/api/auth/register",
        json={
            "full_name": "Nadia Founder",
            "email": "founder@brightco.test",
            "organization_name": "Bright Co. Philippines",
            "password": "Password123!",
            "consent": True,
        },
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["status"] == "verification_sent"
    assert "access_token" not in resp.cookies
    assert sent["to"] == "founder@brightco.test"
    token = sent["link"].split("token=")[-1]

    blocked = await client.post(
        "/api/auth/login",
        data={"username": "founder@brightco.test", "password": "Password123!"},
    )
    assert blocked.status_code == 403, blocked.text

    verified = await client.post("/api/auth/verify-email", json={"token": token})
    assert verified.status_code == 200, verified.text

    me = await client.get("/api/auth/me")
    assert me.status_code == 200, me.text
    assert me.json()["email"] == "founder@brightco.test"
    assert me.json()["role"] == "employer"
    assert me.json()["organization_name"] == "Bright Co. Philippines"

    reuse = await client.post("/api/auth/verify-email", json={"token": token})
    assert reuse.status_code == 400, reuse.text


@pytest.mark.asyncio
async def test_resend_verification_is_enumeration_safe(client):
    """Unknown and already-verified emails both return 202."""
    for email in ("nobody@nowhere.test", EMPLOYER_EMAIL):
        r = await client.post("/api/auth/resend-verification", json={"email": email})
        assert r.status_code == 202, r.text


@pytest.mark.asyncio
async def test_register_rejects_duplicate_email(client):
    """A duplicate email (case-insensitive) is a 409, not a silent merge."""
    resp = await client.post(
        "/api/auth/register",
        json={
            "full_name": "Impostor",
            "email": EMPLOYER_EMAIL.upper(),
            "organization_name": "Fresh Tenant",
            "password": "Password123!",
            "consent": True,
        },
    )
    assert resp.status_code == 409, resp.text


@pytest.mark.asyncio
async def test_register_rejects_duplicate_organization_name(client):
    """A tenant name already in use is rejected; the registrant is not attached."""
    resp = await client.post(
        "/api/auth/register",
        json={
            "full_name": "Someone Else",
            "email": "owner@fresh.test",
            "organization_name": "Acme Philippines Corp.",
            "password": "Password123!",
            "consent": True,
        },
    )
    assert resp.status_code == 409, resp.text


@pytest.mark.asyncio
async def test_register_rejects_short_password(client):
    """Registration enforces the same 8-character password floor as the rest of auth."""
    resp = await client.post(
        "/api/auth/register",
        json={
            "full_name": "Shorty",
            "email": "shorty@fresh.test",
            "organization_name": "Shorty LLC",
            "password": "short",
            "consent": True,
        },
    )
    assert resp.status_code == 422, resp.text


@pytest.mark.asyncio
async def test_register_requires_privacy_consent(client):
    """Registration without accepting the Data Privacy notice is rejected."""
    base = {
        "full_name": "No Consent",
        "email": "noconsent@fresh.test",
        "organization_name": "No Consent Co",
        "password": "Password123!",
    }
    missing = await client.post("/api/auth/register", json=base)
    assert missing.status_code == 422, missing.text

    refused = await client.post("/api/auth/register", json={**base, "consent": False})
    assert refused.status_code == 422, refused.text

    accepted = await client.post("/api/auth/register", json={**base, "consent": True})
    assert accepted.status_code == 202, accepted.text


def test_verify_password_handles_malformed_hash():
    """verify_password returns False gracefully on malformed or empty hash inputs."""
    assert verify_password("anything", "not-a-valid-hash") is False
    assert verify_password("anything", "") is False


def test_login_throttle_blocks_after_max_failures():
    """The per-email throttle blocks once the failure window is saturated."""
    from backend.routers import auth as auth_routes

    store = auth_routes._FAILED_ATTEMPTS
    store.clear()
    try:
        key = "blocked@example.com"
        for _ in range(auth_routes._MAX_FAILED_ATTEMPTS):
            assert auth_routes._is_rate_limited(key) is False
            auth_routes._record_failure(key)
        assert auth_routes._is_rate_limited(key) is True

        auth_routes._clear_failures(key)
        assert auth_routes._is_rate_limited(key) is False
    finally:
        store.clear()


@pytest.mark.asyncio
async def test_login_allows_five_attempts_before_the_lockout_message(client):
    """A user gets 5 failed sign-ins; "try again later" starts on the 6th request."""
    from backend.routers import auth as auth_routes

    assert auth_routes._MAX_FAILED_ATTEMPTS == 5

    key = EMPLOYER_EMAIL.lower()
    store = auth_routes._FAILED_ATTEMPTS
    store.pop(key, None)
    try:
        for _ in range(auth_routes._MAX_FAILED_ATTEMPTS):
            response = await client.post(
                "/api/auth/login",
                data={"username": EMPLOYER_EMAIL, "password": "NotThePassword1!"},
            )
            assert response.status_code == 401, response.text
            assert response.json()["detail"] == "Incorrect email or password"

        blocked = await client.post(
            "/api/auth/login",
            data={"username": EMPLOYER_EMAIL, "password": "NotThePassword1!"},
        )
        assert blocked.status_code == 429, blocked.text
        assert "try again later" in blocked.json()["detail"]
    finally:
        store.pop(key, None)


def test_login_throttle_evicts_oldest_not_all(monkeypatch):
    """At capacity, a new failure evicts only the oldest key.

    A rotating attacker must not be able to flush every existing throttle in
    one shot (the previous `store.clear()` behaviour).
    """
    from backend.routers import auth as auth_routes

    monkeypatch.setattr(auth_routes, "_MAX_TRACKED_KEYS", 3)
    store = auth_routes._FAILED_ATTEMPTS
    store.clear()
    try:
        for key in ("a", "b", "c"):
            auth_routes._record_failure(key)
        assert list(store) == ["a", "b", "c"]

        auth_routes._record_failure("d")
        # Only the oldest was evicted; the others survive alongside the new key.
        assert list(store) == ["b", "c", "d"]
    finally:
        store.clear()


def _capture_reset(monkeypatch, sent):
    async def _fake(to_email, full_name, reset_link, ttl):
        sent["to"] = to_email
        sent["link"] = reset_link
        return True

    monkeypatch.setattr("backend.routers.auth.send_password_reset_email", _fake)


@pytest.mark.asyncio
async def test_forgot_password_is_enumeration_safe(client):
    """Unknown and known emails both return 202 (no account enumeration)."""
    unknown = await client.post(
        "/api/auth/forgot-password", json={"email": "nobody@nowhere.test"}
    )
    assert unknown.status_code == 202, unknown.text

    known = await client.post("/api/auth/forgot-password", json={"email": SUPERVISOR_EMAIL})
    assert known.status_code == 202, known.text


@pytest.mark.asyncio
async def test_password_reset_flow_is_single_use(client, monkeypatch):
    """A reset link sets a new password once; it cannot be reused."""
    sent: dict = {}
    _capture_reset(monkeypatch, sent)

    requested = await client.post("/api/auth/forgot-password", json={"email": SUPERVISOR_EMAIL})
    assert requested.status_code == 202, requested.text
    assert sent["to"] == SUPERVISOR_EMAIL
    token = sent["link"].split("token=")[-1]

    reset = await client.post(
        "/api/auth/reset-password",
        json={"token": token, "new_password": "NewPassword123!"},
    )
    assert reset.status_code == 200, reset.text

    old = await client.post(
        "/api/auth/login", data={"username": SUPERVISOR_EMAIL, "password": DEFAULT_PASSWORD}
    )
    assert old.status_code == 401

    new = await client.post(
        "/api/auth/login", data={"username": SUPERVISOR_EMAIL, "password": "NewPassword123!"}
    )
    assert new.status_code == 200

    reuse = await client.post(
        "/api/auth/reset-password",
        json={"token": token, "new_password": "Another123!"},
    )
    assert reuse.status_code == 400, reuse.text


@pytest.mark.asyncio
async def test_reset_password_rejects_unknown_and_expired_tokens(client, monkeypatch):
    """An unknown token or an expired one is a 400."""
    bad = await client.post(
        "/api/auth/reset-password",
        json={"token": "not-a-real-token", "new_password": "Password123!"},
    )
    assert bad.status_code == 400, bad.text

    sent: dict = {}
    _capture_reset(monkeypatch, sent)
    await client.post("/api/auth/forgot-password", json={"email": SUPERVISOR_EMAIL})
    token = sent["link"].split("token=")[-1]

    from sqlalchemy import update

    from backend.database import async_session_maker
    from backend.models import PasswordResetToken

    async with async_session_maker() as session:
        await session.execute(
            update(PasswordResetToken).values(
                expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)
            )
        )
        await session.commit()

    expired = await client.post(
        "/api/auth/reset-password",
        json={"token": token, "new_password": "Password123!"},
    )
    assert expired.status_code == 400, expired.text


def test_validate_password_policy():
    """The policy needs 8+ chars, an uppercase, a lowercase, and a digit."""
    from backend.schemas import validate_password

    for bad in ("short", "alllowercase1", "ALLUPPERCASE1", "NoDigitsHereHere"):
        with pytest.raises(ValueError):
            validate_password(bad)
    assert validate_password("Password123!") == "Password123!"


@pytest.mark.asyncio
async def test_weak_password_is_rejected(client):
    """A password that fails the policy is a 422 at registration."""
    resp = await client.post(
        "/api/auth/register",
        json={
            "full_name": "Weak Pass",
            "email": "weak@fresh.test",
            "organization_name": "Weak Co",
            "password": "alllowercase1",
        },
    )
    assert resp.status_code == 422, resp.text
