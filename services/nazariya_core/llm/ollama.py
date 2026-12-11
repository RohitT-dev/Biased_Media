"""Helpers for Ollama servers on other machines in the LAN (a PC with a GPU, a Mac, ...).

The router talks to Ollama through its OpenAI-compatible API (`<host>:11434/v1`). The admin panel uses
Ollama's native API (`/api/tags`) to list the models installed on a machine, to pick them for a stage.
"""

from __future__ import annotations

import ipaddress
import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

DEFAULT_PORT = 11434
NODE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


class OllamaError(Exception):
    pass


def normalize_base_url(address: str) -> str:
    """'192.168.1.50', '192.168.1.50:11434', 'gpu-pc.local' or 'http://host:11434[/v1]' -> 'http://host:port/v1'."""
    raw = address.strip()
    if not raw:
        raise OllamaError("Enter the PC's address, e.g. 192.168.1.50")
    if "://" not in raw:
        raw = "http://" + raw
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise OllamaError(f"Not a valid address: {address!r}")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise OllamaError("Give just the host and port, e.g. 192.168.1.50:11434")
    path = parts.path.rstrip("/")
    if path not in ("", "/v1"):
        raise OllamaError("Give just the host and port, e.g. 192.168.1.50:11434")
    host = parts.hostname if ":" not in parts.hostname else f"[{parts.hostname}]"  # IPv6
    try:
        port = parts.port
    except ValueError as e:
        raise OllamaError(f"Not a valid port in {address!r}") from e
    if port is None and parts.scheme == "http":
        # plain http with no port = Ollama's default; https without a port = a reverse proxy
        port = DEFAULT_PORT
    netloc = f"{host}:{port}" if port else host
    return f"{parts.scheme}://{netloc}/v1"


_CGNAT = ipaddress.ip_network("100.64.0.0/10")  # Tailscale and similar private overlays


def _is_lan(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return False  # incl. 169.254.169.254 (cloud metadata)
    return ip.is_loopback or ip.is_private or (isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT)


def ensure_lan(base_url: str) -> None:
    """Ollama nodes must be in your own network, given by IP address (a hostname could later be re-pointed
    elsewhere by DNS, so names are refused). 'localhost' means this machine."""
    host = urlsplit(base_url).hostname or ""
    if host == "localhost":
        return
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError as e:
        raise OllamaError(f"Use the PC's IP address (e.g. 192.168.1.50), not a name: {host!r}") from e
    if not _is_lan(ip):
        raise OllamaError(
            f"{ip} is not in your local network: only 192.168.x.x, 10.x.x.x, 172.16-31.x.x, "
            "Tailscale 100.x or this machine can be Ollama nodes"
        )


def is_lan_url(base_url: str) -> bool:
    try:
        ensure_lan(base_url)
    except OllamaError:
        return False
    return True


def server_root(base_url: str) -> str:
    """'http://host:11434/v1' -> 'http://host:11434' (Ollama's native API lives at the root)."""
    url = base_url.rstrip("/")
    return url[: -len("/v1")] if url.endswith("/v1") else url


async def list_models(client: httpx.AsyncClient, base_url: str, *, timeout: float = 5.0) -> dict[str, Any]:  # noqa: ASYNC109
    """Models installed on an Ollama server, plus its version and the round-trip time."""
    ensure_lan(base_url)
    root = server_root(base_url)
    started = time.monotonic()
    try:
        resp = await client.get(root + "/api/tags", timeout=timeout)
    except httpx.HTTPError as e:
        raise OllamaError(
            f"Can't reach Ollama at {root} ({type(e).__name__}). On that PC, run Ollama with "
            "OLLAMA_HOST=0.0.0.0 and allow port 11434 through its firewall (LAN only)."
        ) from e
    latency = int((time.monotonic() - started) * 1000)
    if resp.status_code != 200:
        raise OllamaError(f"{root} did not answer like an Ollama server (HTTP {resp.status_code})")
    try:
        data = resp.json()
    except ValueError as e:
        raise OllamaError(f"{root} did not answer like an Ollama server") from e
    version = None
    try:
        v = await client.get(root + "/api/version", timeout=timeout)
        if v.status_code == 200:
            version = v.json().get("version")
    except (httpx.HTTPError, ValueError):
        pass
    models = []
    for m in data.get("models", []):
        details = m.get("details") or {}
        name = m.get("name") or m.get("model")
        if not name:
            continue
        models.append({
            "name": name,
            "size_bytes": m.get("size"),
            "parameter_size": details.get("parameter_size"),
            "quantization": details.get("quantization_level"),
            "family": details.get("family"),
            "is_embedding": _looks_like_embedding(name, details),
        })
    models.sort(key=lambda m: m["name"])
    return {"base_url": root + "/v1", "version": version, "latency_ms": latency, "models": models}


def _looks_like_embedding(name: str, details: dict[str, Any]) -> bool:
    fams = {details.get("family") or "", *(details.get("families") or [])}
    n = name.lower()
    if any(k in n for k in ("embed", "bge", "e5-", "gte-", "minilm")):
        return True
    return bool(fams & {"bert", "nomic-bert"})
