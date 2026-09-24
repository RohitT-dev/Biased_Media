"""Decode Google News RSS links (news.google.com/rss/articles/CBMi…) to the publisher's article URL.

Two formats exist:
  * legacy — the article id is base64 of a small protobuf containing the URL directly (decoded offline);
  * current — the id is opaque ("AU_yqL…"); Google's own page exposes a signature + timestamp that are exchanged
    for the URL through the `batchexecute` endpoint.

Google rate-limits this, so calls are spaced (default 1 per 2 s per worker) and results are cached in memory.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
import time
from urllib.parse import quote, urlsplit

import httpx

GNEWS_HOST = "news.google.com"
BATCH_URL = "https://news.google.com/_/DotsSplashUi/data/batchexecute"
_SG = re.compile(r'data-n-a-sg="([^"]+)"')
_TS = re.compile(r'data-n-a-ts="([^"]+)"')


class GNewsDecodeError(Exception):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


def is_gnews_url(url: str) -> bool:
    parts = urlsplit(url)
    return (parts.hostname or "").endswith(GNEWS_HOST) and "/articles/" in parts.path


def article_id(url: str) -> str:
    path = urlsplit(url).path
    if "/articles/" not in path:
        raise GNewsDecodeError(f"not a Google News article URL: {url}")
    return path.split("/articles/", 1)[1].split("/")[0]


def decode_legacy(aid: str) -> str | None:
    """Offline decode for old-style ids. Returns None when the id needs the online method."""
    try:
        data = base64.urlsafe_b64decode(aid + "=" * (-len(aid) % 4))
    except (ValueError, binascii.Error):
        return None
    prefix = b"\x08\x13\x22"
    if not data.startswith(prefix):
        return None
    data = data[len(prefix):]
    if not data:
        return None
    length = data[0]
    if length >= 0x80:  # varint: two bytes
        if len(data) < 2:
            return None
        length = (length & 0x7F) | (data[1] << 7)
        data = data[2:]
    else:
        data = data[1:]
    try:
        url = data[:length].decode("utf-8")
    except UnicodeDecodeError:
        return None
    if url.startswith("AU_yqL") or not url.startswith(("http://", "https://")):
        return None  # new-style payload
    return url


def parse_signature(html: str) -> tuple[str, str]:
    sg, ts = _SG.search(html), _TS.search(html)
    if not sg or not ts:
        raise GNewsDecodeError("signature/timestamp not found on the Google News page", retryable=True)
    return sg.group(1), ts.group(1)


def build_batch_payload(aid: str, timestamp: str, signature: str) -> str:
    inner = (
        '["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],'
        f'"X","X",1,[1,1,1],1,1,null,0,0,null,0],"{aid}",{timestamp},"{signature}"]'
    )
    return "f.req=" + quote(json.dumps([[["Fbv4je", inner]]]))


def parse_batch_response(text: str) -> str:
    try:
        chunk = text.split("\n\n")[1]
        outer = json.loads(chunk)
        payload = json.loads(outer[0][2])
        url = payload[1]
    except (IndexError, ValueError, TypeError) as e:
        raise GNewsDecodeError(f"unexpected batchexecute response: {text[:200]!r}") from e
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        raise GNewsDecodeError(f"decoded value is not a URL: {url!r}")
    return url


class GNewsDecoder:
    def __init__(self, client: httpx.AsyncClient | None = None, *, min_interval: float = 2.0) -> None:
        self.client = client or httpx.AsyncClient(
            timeout=20, headers={"User-Agent": "Mozilla/5.0 (compatible; NazariyaBot/0.1)"}
        )
        self.min_interval = min_interval
        self._lock = asyncio.Lock()
        self._last = 0.0
        self._cache: dict[str, str] = {}

    async def decode(self, url: str) -> str:
        aid = article_id(url)
        if aid in self._cache:
            return self._cache[aid]
        legacy = decode_legacy(aid)
        if legacy:
            self._cache[aid] = legacy
            return legacy
        async with self._lock:  # space out calls to Google
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                page = await self.client.get(f"https://news.google.com/rss/articles/{aid}")
                if page.status_code == 429:
                    raise GNewsDecodeError("rate limited by Google News", retryable=True)
                page.raise_for_status()
                signature, timestamp = parse_signature(page.text)
                resp = await self.client.post(
                    BATCH_URL,
                    content=build_batch_payload(aid, timestamp, signature),
                    headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
                )
                if resp.status_code == 429:
                    raise GNewsDecodeError("rate limited by Google News", retryable=True)
                resp.raise_for_status()
            except httpx.HTTPError as e:
                raise GNewsDecodeError(f"Google News request failed: {e}", retryable=True) from e
            finally:
                self._last = time.monotonic()
        decoded = parse_batch_response(resp.text)
        self._cache[aid] = decoded
        return decoded
