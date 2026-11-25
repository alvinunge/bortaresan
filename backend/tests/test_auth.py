import base64
import hashlib
import hmac
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt

from app.auth.security import LOGIN_LIMIT, decode_token
from app.config import get_settings

PW = "correct-horse-1"


# Signup logs in via a hardened cookie, /me works, duplicates and weak passwords are rejected.
async def test_signup_me_and_duplicates(alice: Any, new_client: Callable[[], httpx.AsyncClient]):
    client, user = alice
    me = await client.get("/me")
    assert me.json()["email"] == "alice@example.com" and "password_hash" not in me.json()
    assert user["home_airport"] is None
    dup = await new_client().post(
        "/auth/signup", json={"email": "ALICE@example.com", "password": PW, "name": "X"}
    )
    assert dup.status_code == 409
    weak = await new_client().post(
        "/auth/signup", json={"email": "c@example.com", "password": "short", "name": "X"}
    )
    assert weak.status_code == 422


# The auth cookie is httpOnly and SameSite=Lax.
async def test_cookie_flags(new_client: Callable[[], httpx.AsyncClient], db: Any):
    res = await new_client().post(
        "/auth/signup", json={"email": "c@example.com", "password": PW, "name": "X"}
    )
    cookie = res.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


# Login works, wrong password and unknown email give the same answer, logout ends the session.
async def test_login_logout(alice: Any, new_client: Callable[[], httpx.AsyncClient]):
    c = new_client()
    ok = await c.post("/auth/login", json={"email": "alice@example.com", "password": PW})
    assert ok.status_code == 200 and (await c.get("/me")).status_code == 200
    bad = await new_client().post(
        "/auth/login", json={"email": "alice@example.com", "password": "x"}
    )
    ghost = await new_client().post(
        "/auth/login", json={"email": "no@example.com", "password": "x"}
    )
    assert (bad.status_code, bad.json()) == (ghost.status_code, ghost.json()) == (401, bad.json())
    assert (await c.post("/auth/logout")).status_code == 204
    c.cookies.clear()
    assert (await c.get("/me")).status_code == 401


# Profile update sets and clears the home airport; invalid codes are rejected.
async def test_patch_me_clears_airport(alice: Any):
    client, _ = alice
    assert (await client.patch("/me", json={"home_airport": "arn"})).json()["home_airport"] == "ARN"
    assert (await client.patch("/me", json={"name": "New"})).json()["home_airport"] == "ARN"
    cleared = await client.patch("/me", json={"home_airport": None})
    assert cleared.json()["home_airport"] is None and cleared.json()["name"] == "New"
    assert (await client.get("/me")).json()["home_airport"] is None
    assert (await client.patch("/me", json={"home_airport": "TOOLONG"})).status_code == 422


# Password change needs the current password; afterwards only the new one logs in.
async def test_change_password(alice: Any, new_client: Callable[[], httpx.AsyncClient]):
    client, _ = alice
    wrong = await client.post(
        "/me/password", json={"current_password": "no", "new_password": "n3w-password"}
    )
    assert wrong.status_code == 400
    ok = await client.post(
        "/me/password", json={"current_password": PW, "new_password": "n3w-password"}
    )
    assert ok.status_code == 204
    login = lambda p: new_client().post(  # noqa: E731
        "/auth/login", json={"email": "alice@example.com", "password": p}
    )
    assert (await login(PW)).status_code == 401
    assert (await login("n3w-password")).status_code == 200


# Login is rate limited per IP.
async def test_login_rate_limit(new_client: Callable[[], httpx.AsyncClient], db: Any):
    c = new_client()
    codes = [
        (await c.post("/auth/login", json={"email": "x@example.com", "password": "x"})).status_code
        for _ in range(LOGIN_LIMIT + 1)
    ]
    assert codes[:LOGIN_LIMIT] == [401] * LOGIN_LIMIT and codes[-1] == 429


# Signup shares the limiter, so account creation cannot be spammed from one IP.
async def test_signup_rate_limit(new_client: Callable[[], httpx.AsyncClient], db: Any):
    c = new_client()
    codes = [
        (
            await c.post(
                "/auth/signup", json={"email": f"u{i}@example.com", "password": PW, "name": "X"}
            )
        ).status_code
        for i in range(LOGIN_LIMIT + 1)
    ]
    assert codes[-1] == 429


# Forged, expired, alg=none and unsigned tokens are all rejected.
async def test_token_validation(alice: Any, new_client: Callable[[], httpx.AsyncClient]):
    _, user = alice
    secret = "test-secret-test-secret-test-secret-0123"
    now = datetime.now(UTC)
    tokens = {
        "wrong key": jwt.encode(
            {"sub": user["id"], "exp": now + timedelta(hours=1)}, "k" * 40, "HS256"
        ),
        "expired": jwt.encode(
            {"sub": user["id"], "exp": now - timedelta(hours=1)}, secret, "HS256"
        ),
        "no exp": jwt.encode({"sub": user["id"]}, secret, "HS256"),
        "alg none": jwt.encode({"sub": user["id"], "exp": now + timedelta(hours=1)}, None, "none"),  # type: ignore[arg-type]
        "other alg": jwt.encode(
            {"sub": user["id"], "exp": now + timedelta(hours=1)}, secret, "HS512"
        ),
        "garbage": "not.a.jwt",
    }
    for name, token in tokens.items():
        c = new_client()
        c.cookies.set("access_token", token)
        assert (await c.get("/me")).status_code == 401, name


# With no JWT secret configured, tokens HMAC-signed with an empty key are not accepted.
def test_empty_secret_rejects_tokens(monkeypatch: Any):
    def b64(data: bytes) -> bytes:
        return base64.urlsafe_b64encode(data).rstrip(b"=")

    exp = int((datetime.now(UTC) + timedelta(hours=1)).timestamp())
    signing = (
        b64(b'{"alg":"HS256","typ":"JWT"}')
        + b"."
        + b64(json.dumps({"sub": "x", "exp": exp}).encode())
    )
    token = (signing + b"." + b64(hmac.new(b"", signing, hashlib.sha256).digest())).decode()
    monkeypatch.setenv("JWT_SECRET", "")
    get_settings.cache_clear()
    assert decode_token(token) is None
