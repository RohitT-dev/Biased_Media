"""Claude (Anthropic Messages API) transport.

Claude does not speak the OpenAI chat format natively, so this module translates the router's OpenAI-style
messages into a Messages API request and the response back into a `ChatResult`:

- system messages become the top-level `system` field;
- structured output uses `output_config.format` (JSON schema), after making the Pydantic schema "strict"
  (every object closed, numeric/length limits moved into descriptions — Pydantic still enforces them);
- if the API rejects the schema (400), we retry once without it: the schema is also in the system prompt,
  and the router validates + repairs the JSON anyway;
- the API does not return a cost, so it is computed from `price_in_per_mtok` / `price_out_per_mtok` in the
  route's params. That is what keeps Claude under the daily paid cap.

Claude has no embeddings endpoint; `embed` stages must stay on Ollama.
"""

from __future__ import annotations

import copy
import math
import time
from typing import Any

import httpx

from .transport import ChatResult, TransportError, post_json, raise_for_status
from .types import Node, Route

ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MAX_TOKENS = 8192

# Forwarded as-is from route params. (No `seed`: the Messages API has none.)
_PASSTHROUGH_PARAMS = ("temperature", "top_p", "top_k", "stop_sequences")

# JSON-schema keywords the structured-output compiler doesn't enforce/accept; moved into the description.
_CONSTRAINT_KEYS = (
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "uniqueItems",
    "pattern",
    "format",
    "minProperties",
    "maxProperties",
)
_DROP_KEYS = ("default", "examples")

# Published list prices (USD per 1M tokens), used to pre-fill the admin picker. Routes store their own copy
# in params, so editing this table never changes recorded costs.
# Source: platform.claude.com/docs/en/models/overview
KNOWN_PRICES: dict[str, tuple[float, float]] = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
}


def headers(api_key: str) -> dict[str, str]:
    h = {"content-type": "application/json", "anthropic-version": ANTHROPIC_VERSION}
    if api_key:
        h["x-api-key"] = api_key
    return h


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a Pydantic JSON schema that Claude's structured-output mode accepts."""
    out = copy.deepcopy(schema)
    _strictify(out)
    return out


def _strictify(node: Any) -> None:
    if isinstance(node, list):
        for item in node:
            _strictify(item)
        return
    if not isinstance(node, dict):
        return
    notes = []
    for key in _CONSTRAINT_KEYS:
        if key in node and not isinstance(node[key], dict):
            # minItems 0/1 is supported; anything else becomes a hint.
            if key == "minItems" and node[key] in (0, 1):
                continue
            notes.append(f"{key}={node.pop(key)}")
    for key in _DROP_KEYS:
        node.pop(key, None)
    if notes:
        desc = node.get("description", "")
        node["description"] = (desc + " " if desc else "") + "(" + ", ".join(notes) + ")"
    if node.get("type") == "object" or "properties" in node:
        node["additionalProperties"] = False
    for value in node.values():
        _strictify(value)


def to_messages(messages: list[dict[str, str]]) -> tuple[str, list[dict[str, str]]]:
    """Split OpenAI-style messages into (system, alternating user/assistant turns)."""
    system_parts: list[str] = []
    turns: list[dict[str, str]] = []
    for m in messages:
        role, content = m["role"], m.get("content") or ""
        if role == "system":
            system_parts.append(content)
            continue
        role = "assistant" if role == "assistant" else "user"
        if turns and turns[-1]["role"] == role:
            turns[-1] = {"role": role, "content": turns[-1]["content"] + "\n\n" + content}
        else:
            turns.append({"role": role, "content": content})
    if not turns or turns[0]["role"] != "user":
        turns.insert(0, {"role": "user", "content": "Begin."})
    return "\n\n".join(system_parts), turns


def build_body(
    route: Route,
    messages: list[dict[str, str]],
    schema: dict[str, Any] | None,
    *,
    use_output_format: bool = True,
) -> dict[str, Any]:
    system, turns = to_messages(messages)
    body: dict[str, Any] = {
        "model": route.model,
        "max_tokens": int(route.params.get("max_tokens", DEFAULT_MAX_TOKENS)),
        "messages": turns,
    }
    if system:
        body["system"] = system
    for k in _PASSTHROUGH_PARAMS:
        if k in route.params:
            body[k] = route.params[k]
    if schema is not None and use_output_format:
        body["output_config"] = {"format": {"type": "json_schema", "schema": strict_schema(schema)}}
    return body


# For Claude routes with no valid saved prices: deliberately high, so spend is over- not under-counted.
FALLBACK_PRICES: tuple[float, float] = (15.0, 75.0)


def route_prices(route: Route) -> tuple[float, float]:
    """Per-1M-token (input, output) prices: saved on the route, else list price, else a high default."""
    try:
        p_in = float(route.params["price_in_per_mtok"])
        p_out = float(route.params["price_out_per_mtok"])
        if math.isfinite(p_in) and math.isfinite(p_out) and p_in >= 0 and p_out >= 0:
            return p_in, p_out
    except (KeyError, TypeError, ValueError):
        pass
    return KNOWN_PRICES.get(route.model, FALLBACK_PRICES)


def cost_usd(route: Route, usage: dict[str, Any]) -> float:
    p_in, p_out = route_prices(route)
    # Cache writes/reads are billed differently; charging them at the input price over-estimates, which is the
    # safe direction for a spending cap.
    tokens_in = sum(
        int(usage.get(k) or 0)
        for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    tokens_out = int(usage.get("output_tokens") or 0)
    return round((tokens_in * float(p_in) + tokens_out * float(p_out)) / 1_000_000, 6)


def parse_response(route: Route, data: dict[str, Any], latency_ms: int) -> ChatResult:
    if data.get("stop_reason") == "refusal":
        raise TransportError("claude declined this request (stop_reason=refusal)", retryable=False)
    blocks = data.get("content")
    if not isinstance(blocks, list):
        raise TransportError(f"malformed response: {str(data)[:200]}", retryable=True)
    text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
    raw = data.get("usage") or {}
    usage: dict[str, Any] = {
        **raw,
        # Same keys the OpenAI-compatible providers use, so `llm_calls` logging is uniform.
        "prompt_tokens": raw.get("input_tokens"),
        "completion_tokens": raw.get("output_tokens"),
        "stop_reason": data.get("stop_reason"),
    }
    cost = cost_usd(route, raw)
    if cost is not None:
        usage["cost"] = cost
    return ChatResult(
        content=text, model_used=str(data.get("model") or route.model), latency_ms=latency_ms, usage=usage
    )


async def chat(
    client: httpx.AsyncClient,
    node: Node,
    route: Route,
    api_key: str,
    messages: list[dict[str, str]],
    schema: dict[str, Any] | None = None,
    *,
    timeout: float = 120.0,
) -> ChatResult:
    if not api_key:
        raise TransportError(f"no API key: set {node.api_key_env or 'ANTHROPIC_API_KEY'}", retryable=False)
    url = node.base_url.rstrip("/") + "/messages"
    started = time.monotonic()
    resp = await post_json(client, url, build_body(route, messages, schema), headers(api_key), timeout)
    if resp.status_code == 400 and schema is not None:
        # Schema too complex / unsupported keyword: retry with prompt-only JSON (router validates + repairs).
        resp = await post_json(
            client,
            url,
            build_body(route, messages, schema, use_output_format=False),
            headers(api_key),
            timeout,
        )
    latency_ms = int((time.monotonic() - started) * 1000)
    raise_for_status(resp)
    return parse_response(route, resp.json(), latency_ms)


async def ping(client: httpx.AsyncClient, node: Node, api_key: str, *, timeout: float = 5.0) -> int:
    if not api_key:
        raise TransportError(f"no API key: set {node.api_key_env or 'ANTHROPIC_API_KEY'}", retryable=False)
    started = time.monotonic()
    try:
        resp = await client.get(
            node.base_url.rstrip("/") + "/models",
            params={"limit": 1},
            headers=headers(api_key),
            timeout=timeout,
        )
    except httpx.HTTPError as e:
        raise TransportError(f"unreachable: {e}") from e
    raise_for_status(resp)
    return int((time.monotonic() - started) * 1000)


async def list_models(client: httpx.AsyncClient, base_url: str, api_key: str) -> list[dict[str, Any]]:
    """Models available to this key (Models API), newest first, with known list prices attached."""
    out: list[dict[str, Any]] = []
    params: dict[str, Any] = {"limit": 100}
    for _ in range(5):  # a handful of pages is plenty
        resp = await client.get(
            base_url.rstrip("/") + "/models", params=params, headers=headers(api_key), timeout=20
        )
        raise_for_status(resp)
        data = resp.json()
        for m in data.get("data", []):
            price = KNOWN_PRICES.get(m["id"])
            out.append(
                {
                    "id": m["id"],
                    "name": m.get("display_name") or m["id"],
                    "context_length": m.get("max_input_tokens"),
                    "max_output_tokens": m.get("max_tokens"),
                    "prompt_price_per_mtok": price[0] if price else None,
                    "completion_price_per_mtok": price[1] if price else None,
                }
            )
        if not data.get("has_more"):
            break
        params["after_id"] = data.get("last_id")
    return out
