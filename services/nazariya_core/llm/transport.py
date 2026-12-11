"""OpenAI-compatible HTTP transport shared by Ollama (local + cloud), OpenRouter and Gemini.

Claude nodes (kind `anthropic`) are dispatched to `anthropic.py`, which speaks the native Messages API.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from .types import Node, Route

# Params forwarded to every provider, and OpenRouter-only routing params.
_COMMON_PARAMS = ("temperature", "top_p", "max_tokens", "seed")
_OPENROUTER_PARAMS = ("provider", "plugins", "models", "transforms")


class TransportError(Exception):
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = True) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable


@dataclass
class ChatResult:
    content: str
    model_used: str
    latency_ms: int
    usage: dict[str, Any] = field(default_factory=dict)

    @property
    def cost_usd(self) -> float | None:
        cost = self.usage.get("cost")
        return float(cost) if cost is not None else None


def _headers(node: Node, api_key: str) -> dict[str, str]:
    h = {"Content-Type": "application/json"}
    if api_key:
        h["Authorization"] = f"Bearer {api_key}"
    if node.kind == "openrouter":
        h["X-Title"] = "Nazariya"
    return h


def build_chat_body(
    node: Node,
    route: Route,
    messages: list[dict[str, str]],
    schema: dict[str, Any] | None,
    *,
    json_object_only: bool = False,
) -> dict[str, Any]:
    body: dict[str, Any] = {"model": route.model, "messages": messages, "stream": False}
    for k in _COMMON_PARAMS:
        if k in route.params:
            body[k] = route.params[k]
    if node.kind == "openrouter":
        for k in _OPENROUTER_PARAMS:
            if k in route.params:
                body[k] = route.params[k]
        body["usage"] = {"include": True}  # returns cost in the usage block
    if schema is not None:
        if json_object_only:
            body["response_format"] = {"type": "json_object"}
        else:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": schema},
            }
    return body


async def chat(
    client: httpx.AsyncClient,
    node: Node,
    route: Route,
    api_key: str,
    messages: list[dict[str, str]],
    schema: dict[str, Any] | None = None,
    *,
    timeout: float = 90.0,
) -> ChatResult:
    if node.kind == "anthropic":
        from . import anthropic

        return await anthropic.chat(client, node, route, api_key, messages, schema, timeout=max(timeout, 120.0))
    url = node.base_url.rstrip("/") + "/chat/completions"
    body = build_chat_body(node, route, messages, schema)
    started = time.monotonic()
    resp = await post_json(client, url, body, _headers(node, api_key), timeout)
    if resp.status_code == 400 and schema is not None:
        # Some providers reject json_schema; retry once with plain JSON mode (schema is also in the prompt).
        body = build_chat_body(node, route, messages, schema, json_object_only=True)
        resp = await post_json(client, url, body, _headers(node, api_key), timeout)
    latency_ms = int((time.monotonic() - started) * 1000)
    raise_for_status(resp)
    data = resp.json()
    try:
        content = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as e:
        raise TransportError(f"malformed response: {str(data)[:200]}", retryable=True) from e
    return ChatResult(
        content=content,
        model_used=str(data.get("model") or route.model),
        latency_ms=latency_ms,
        usage=data.get("usage") or {},
    )


async def embed(
    client: httpx.AsyncClient, node: Node, route: Route, api_key: str, texts: list[str], *, timeout: float = 120.0
) -> list[list[float]]:
    if node.kind == "anthropic":
        raise TransportError("Claude has no embeddings endpoint; route the embed stage to Ollama", retryable=False)
    url = node.base_url.rstrip("/") + "/embeddings"
    resp = await post_json(client, url, {"model": route.model, "input": texts}, _headers(node, api_key), timeout)
    raise_for_status(resp)
    data = resp.json()
    return [item["embedding"] for item in sorted(data["data"], key=lambda d: d.get("index", 0))]


async def ping(client: httpx.AsyncClient, node: Node, api_key: str, *, timeout: float = 5.0) -> int:
    """Health check: GET /models. Returns latency in ms or raises TransportError."""
    if node.kind == "anthropic":
        from . import anthropic

        return await anthropic.ping(client, node, api_key, timeout=timeout)
    url = node.base_url.rstrip("/") + "/models"
    started = time.monotonic()
    try:
        resp = await client.get(url, headers=_headers(node, api_key), timeout=timeout)
    except httpx.HTTPError as e:
        raise TransportError(f"unreachable: {e}") from e
    raise_for_status(resp)
    return int((time.monotonic() - started) * 1000)


async def post_json(
    client: httpx.AsyncClient, url: str, body: dict[str, Any], headers: dict[str, str], timeout: float
) -> httpx.Response:
    try:
        return await client.post(url, json=body, headers=headers, timeout=timeout)
    except httpx.TimeoutException as e:
        raise TransportError(f"timeout: {e}", retryable=True) from e
    except httpx.HTTPError as e:
        raise TransportError(f"transport: {e}", retryable=True) from e


def raise_for_status(resp: httpx.Response) -> None:
    if resp.status_code < 400:
        return
    snippet = resp.text[:300]
    retryable = resp.status_code in (408, 409, 425, 429) or resp.status_code >= 500
    raise TransportError(f"HTTP {resp.status_code}: {snippet}", status=resp.status_code, retryable=retryable)


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def extract_json(content: str) -> Any:
    """Parse model output as JSON, tolerating code fences and leading/trailing prose."""
    s = _FENCE.sub("", content.strip()).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        start, end = s.find("{"), s.rfind("}")
        if start != -1 and end > start:
            return json.loads(s[start : end + 1])
        raise
