"""Tell the Next.js site to regenerate pages after a publish (on-demand ISR)."""

from __future__ import annotations

import httpx

from nazariya_core.logging import get_logger
from nazariya_core.settings import get_settings

log = get_logger(__name__)


async def revalidate_paths(paths: list[str]) -> None:
    s = get_settings()
    if not s.web_revalidate_url or not s.revalidate_secret:
        return
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(
                s.web_revalidate_url,
                json={"paths": paths},
                headers={"x-revalidate-secret": s.revalidate_secret},
            )
    except httpx.HTTPError:
        log.warning("revalidate_failed", paths=paths, exc_info=True)
