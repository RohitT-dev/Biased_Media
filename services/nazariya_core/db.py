"""Async database access (SQLAlchemy Core + asyncpg).

The schema lives in `supabase/migrations`; queries here are plain SQL via `text()` so they match it 1:1.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from .settings import get_settings


@lru_cache
def get_engine() -> AsyncEngine:
    s = get_settings()
    return create_async_engine(
        s.sqlalchemy_url,
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,
        # Supabase poolers don't support prepared statements; harmless on direct connections.
        connect_args={"statement_cache_size": 0},
    )


@asynccontextmanager
async def transaction(actor_id: UUID | str | None = None) -> AsyncIterator[AsyncConnection]:
    """One transaction. `actor_id` is recorded by the audit trigger for every row changed inside it."""
    async with get_engine().begin() as conn:
        if actor_id:
            await conn.execute(text("select set_config('app.actor_id', :a, true)"), {"a": str(actor_id)})
        yield conn


async def fetch_all(conn: AsyncConnection, sql: str, params: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    res = await conn.execute(text(sql), dict(params or {}))
    return [dict(r._mapping) for r in res]


async def fetch_one(conn: AsyncConnection, sql: str, params: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    res = await conn.execute(text(sql), dict(params or {}))
    row = res.first()
    return dict(row._mapping) if row else None


async def execute(conn: AsyncConnection, sql: str, params: Mapping[str, Any] | None = None) -> int:
    res = await conn.execute(text(sql), dict(params or {}))
    return res.rowcount or 0


def vector_literal(values: list[float]) -> str:
    """pgvector text format: '[0.1,0.2,...]' — cast with ::halfvec in SQL."""
    return "[" + ",".join(f"{v:.6f}" for v in values) + "]"


def as_json(value: Any) -> Any:
    """jsonb may arrive decoded or as a string depending on driver codecs — normalise to Python objects."""
    if isinstance(value, (str, bytes, bytearray)):
        import json

        return json.loads(value)
    return value
