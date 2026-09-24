"""Safe HTTP fetching for scraped URLs.

The worker runs on a home LAN, so a malicious URL in a feed must never reach private addresses
(router admin pages, the Ollama box, etc.). Every hop — including redirects — is resolved and checked.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
import urllib.robotparser
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from .settings import get_settings
from .urls import domain_of


class BlockedURLError(Exception):
    """The URL points somewhere we refuse to fetch (private IP, bad scheme, robots.txt...)."""


class FetchError(Exception):
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable


def is_public_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or (isinstance(addr, ipaddress.IPv4Address) and addr in ipaddress.ip_network("100.64.0.0/10"))  # CGNAT/Tailscale
    )


def check_url_shape(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedURLError(f"scheme not allowed: {parts.scheme!r}")
    if not parts.hostname:
        raise BlockedURLError("missing host")
    if parts.username or parts.password:
        raise BlockedURLError("credentials in URL")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port not in (80, 443, 8080, 8443):
        raise BlockedURLError(f"port not allowed: {port}")
    return parts.hostname, port


async def assert_public_host(host: str, port: int) -> None:
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as e:
            raise FetchError(f"DNS failure for {host}: {e}", retryable=True) from e
        ips = sorted({str(info[4][0]) for info in infos})
    if not ips or not all(is_public_ip(ip) for ip in ips):
        raise BlockedURLError(f"{host} resolves to a non-public address")


class DomainRateLimiter:
    """Simple per-domain spacing (token bucket of size 1). One instance per worker process."""

    def __init__(self, rps: float) -> None:
        self.interval = 1.0 / rps if rps > 0 else 0.0
        self._next: dict[str, float] = {}
        self._lock = asyncio.Lock()

    async def wait(self, domain: str) -> None:
        async with self._lock:
            now = time.monotonic()
            start = max(now, self._next.get(domain, now))
            self._next[domain] = start + self.interval
        delay = start - now
        if delay > 0:
            await asyncio.sleep(delay)


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int
    content_type: str
    text: str


class SafeFetcher:
    def __init__(self, *, max_redirects: int = 5) -> None:
        s = get_settings()
        self.settings = s
        self.max_redirects = max_redirects
        self.limiter = DomainRateLimiter(s.per_domain_rps)
        self._robots: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None]] = {}
        self.client = httpx.AsyncClient(
            follow_redirects=False,
            timeout=s.fetch_timeout_seconds,
            headers={"User-Agent": s.user_agent, "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8"},
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    async def allowed_by_robots(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        cached = self._robots.get(origin)
        if cached and time.time() - cached[0] < 6 * 3600:
            rp = cached[1]
        else:
            rp = urllib.robotparser.RobotFileParser()
            try:
                res = await self._get_raw(origin + "/robots.txt", check_robots=False)
                rp.parse(res.text.splitlines() if res.status == 200 else [])
            except (FetchError, BlockedURLError):
                rp = None  # robots unreachable -> allow, but don't cache failures for long
            self._robots[origin] = (time.time(), rp)
        return True if rp is None else rp.can_fetch(self.settings.user_agent, url)

    async def get(self, url: str) -> FetchResult:
        if not await self.allowed_by_robots(url):
            raise BlockedURLError(f"robots.txt disallows {url}")
        return await self._get_raw(url, check_robots=True)

    async def _get_raw(self, url: str, *, check_robots: bool) -> FetchResult:
        current = url
        for _ in range(self.max_redirects + 1):
            host, port = check_url_shape(current)
            await assert_public_host(host, port)
            await self.limiter.wait(domain_of(current))
            try:
                async with self.client.stream("GET", current) as resp:
                    if resp.is_redirect:
                        location = resp.headers.get("location")
                        if not location:
                            raise FetchError("redirect without location", status=resp.status_code)
                        current = urljoin(current, location)
                        continue
                    if resp.status_code == 429 or resp.status_code >= 500:
                        raise FetchError(f"HTTP {resp.status_code}", status=resp.status_code, retryable=True)
                    if resp.status_code >= 400:
                        raise FetchError(f"HTTP {resp.status_code}", status=resp.status_code, retryable=False)
                    body = bytearray()
                    async for chunk in resp.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > self.settings.fetch_max_bytes:
                            raise FetchError("response too large", status=resp.status_code)
                    encoding = resp.encoding or "utf-8"
                    return FetchResult(
                        url=url,
                        final_url=current,
                        status=resp.status_code,
                        content_type=resp.headers.get("content-type", ""),
                        text=bytes(body).decode(encoding, errors="replace"),
                    )
            except httpx.TimeoutException as e:
                raise FetchError(f"timeout: {e}", retryable=True) from e
            except httpx.TransportError as e:
                raise FetchError(f"transport: {e}", retryable=True) from e
        raise FetchError("too many redirects")
