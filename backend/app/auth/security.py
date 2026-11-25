import asyncio
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Request

from app.config import get_settings
from app.errors import ServiceError

_hasher = PasswordHasher()
# Verified against when the email is unknown, so login timing does not reveal valid emails.
DUMMY_HASH = _hasher.hash("not-a-real-password")


# Hashes a password with argon2 off the event loop.
async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


# Checks a password against an argon2 hash off the event loop.
async def verify_password(password: str, password_hash: str) -> bool:
    def check() -> bool:
        try:
            return _hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False

    return await asyncio.to_thread(check)


# Issues a signed JWT whose subject is the user id.
def create_token(user_id: str) -> str:
    s = get_settings()
    if not s.jwt_secret:
        raise RuntimeError("JWT_SECRET is not configured")
    now = datetime.now(UTC)
    claims = {"sub": user_id, "iat": now, "exp": now + timedelta(minutes=s.jwt_expire_minutes)}
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


# Returns the user id from a valid token, or None if invalid/expired.
def decode_token(token: str) -> str | None:
    secret = get_settings().jwt_secret
    if not secret:  # never verify against an empty key: anyone could forge such tokens
        return None
    try:
        claims: dict[str, Any] = jwt.decode(
            token, secret, algorithms=["HS256"], options={"require": ["exp"]}
        )
    except jwt.PyJWTError:
        return None
    sub = claims.get("sub")
    return sub if isinstance(sub, str) else None


# In-memory sliding window per IP. Production would use Redis so limits are shared across workers.
_attempts: dict[str, deque[float]] = defaultdict(deque)
LOGIN_LIMIT, LOGIN_WINDOW_S = 10, 300


# Dependency: rejects with 429 when an IP exceeds the login attempt limit.
def login_rate_limit(request: Request) -> None:
    key = request.client.host if request.client else "unknown"
    now = time.monotonic()
    window = _attempts[key]
    while window and now - window[0] > LOGIN_WINDOW_S:
        window.popleft()
    if len(window) >= LOGIN_LIMIT:
        raise ServiceError(429, "Too many login attempts, try again later")
    window.append(now)
