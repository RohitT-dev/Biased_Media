from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, Header, Response
from sqlalchemy.ext.asyncio import AsyncConnection

from nazariya_core.db import fetch_one, get_engine
from nazariya_core.settings import get_settings

from .errors import ApiError



async def db() -> AsyncIterator[AsyncConnection]:
    async with get_engine().connect() as conn:
        yield conn


def cache(seconds: int, *, stale: int | None = None) -> Callable[[Response], None]:
    """Dependency that sets CDN-friendly Cache-Control on public responses."""

    def _set(response: Response) -> None:
        swr = stale if stale is not None else seconds * 5
        response.headers["Cache-Control"] = f"public, max-age={min(seconds, 60)}, s-maxage={seconds}, stale-while-revalidate={swr}"

    return _set


@dataclass(frozen=True)
class Staff:
    user_id: str
    email: str | None
    role: str

    def can(self, needed: str) -> bool:
        if self.role == "owner":
            return True
        if needed == "reviewer":
            return self.role in ("reviewer", "editor")
        return self.role == needed


@lru_cache
def _jwks_client() -> jwt.PyJWKClient | None:
    s = get_settings()
    if not s.supabase_url:
        return None
    return jwt.PyJWKClient(s.supabase_url.rstrip("/") + "/auth/v1/.well-known/jwks.json", cache_keys=True)


def _decode(token: str) -> dict[str, Any]:
    s = get_settings()
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") == "HS256":
            if not s.supabase_jwt_secret:
                raise ApiError(401, "auth_not_configured", "SUPABASE_JWT_SECRET is not set")
            return jwt.decode(token, s.supabase_jwt_secret, algorithms=["HS256"], audience="authenticated")
        client = _jwks_client()
        if client is None:
            raise ApiError(401, "auth_not_configured", "SUPABASE_URL is not set")
        key = client.get_signing_key_from_jwt(token)
        return jwt.decode(token, key.key, algorithms=["RS256", "ES256"], audience="authenticated")
    except jwt.PyJWTError as e:
        raise ApiError(401, "invalid_token", str(e)) from e


async def current_staff(
    authorization: str | None = Header(default=None), conn: AsyncConnection = Depends(db)
) -> Staff:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(401, "missing_token", "Authorization: Bearer <supabase access token> required")
    claims = _decode(authorization.split(" ", 1)[1])
    row = await fetch_one(conn, "select role::text as role from user_roles where user_id = cast(:u as uuid)", {"u": claims["sub"]})
    if not row:
        raise ApiError(403, "not_staff", "This account has no editorial role")
    return Staff(user_id=claims["sub"], email=claims.get("email"), role=row["role"])


def require(role: str) -> Callable[..., Coroutine[Any, Any, Staff]]:
    async def _check(staff: Staff = Depends(current_staff)) -> Staff:
        if not staff.can(role):
            raise ApiError(403, "forbidden", f"requires role {role}")
        return staff

    return _check
