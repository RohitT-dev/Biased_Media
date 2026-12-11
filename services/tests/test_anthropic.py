"""Claude transport: request translation, strict schemas, cost, and the HTTP round trip (mocked)."""

import asyncio
import json

import httpx
import pytest
from pydantic import BaseModel, Field

from nazariya_core.llm import Node, Route, transport
from nazariya_core.llm import anthropic as claude

NODE = Node("anthropic", "anthropic", "https://api.anthropic.com/v1", api_key_env="ANTHROPIC_API_KEY")
ROUTE = Route(
    "r-claude",
    "analyse",
    "anthropic",
    "claude-sonnet-5-5",
    is_paid=True,
    params={
        "temperature": 0,
        "max_tokens": 2048,
        "seed": 7,
        "price_in_per_mtok": 2,
        "price_out_per_mtok": 10,
    },
)


class Stance(BaseModel):
    party: str
    score: int = Field(ge=-2, le=2, description="-2..+2")
    quotes: list[str] = Field(default_factory=list, max_length=4)


class Out(BaseModel):
    stances: list[Stance] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


def test_system_messages_move_to_top_level_and_turns_merge():
    system, turns = claude.to_messages(
        [
            {"role": "system", "content": "rules"},
            {"role": "user", "content": "a"},
            {"role": "user", "content": "b"},
            {"role": "assistant", "content": "c"},
            {"role": "user", "content": "d"},
        ]
    )
    assert system == "rules"
    assert turns == [
        {"role": "user", "content": "a\n\nb"},
        {"role": "assistant", "content": "c"},
        {"role": "user", "content": "d"},
    ]


def test_first_turn_is_always_user():
    _, turns = claude.to_messages([{"role": "system", "content": "s"}, {"role": "assistant", "content": "x"}])
    assert turns[0]["role"] == "user"


def test_strict_schema_closes_objects_and_moves_constraints():
    s = claude.strict_schema(Out.model_json_schema())
    assert s["additionalProperties"] is False
    stance = s["$defs"]["Stance"]
    assert stance["additionalProperties"] is False
    score = stance["properties"]["score"]
    assert "minimum" not in score and "maximum" not in score
    assert "minimum=-2" in score["description"] and "maximum=2" in score["description"]
    assert "maxItems" not in stance["properties"]["quotes"]
    assert "default" not in stance["properties"]["quotes"]
    # the original schema is untouched (it is also embedded in the prompt)
    assert "maximum" in Out.model_json_schema()["$defs"]["Stance"]["properties"]["score"]


def test_body_uses_output_config_and_drops_unsupported_params():
    body = claude.build_body(
        ROUTE, [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}], Out.model_json_schema()
    )
    assert body["model"] == "claude-sonnet-5-5"
    assert body["max_tokens"] == 2048
    assert body["system"] == "s"
    assert body["temperature"] == 0
    assert "seed" not in body and "price_in_per_mtok" not in body
    assert body["output_config"]["format"]["type"] == "json_schema"
    no_fmt = claude.build_body(
        ROUTE, [{"role": "user", "content": "u"}], Out.model_json_schema(), use_output_format=False
    )
    assert "output_config" not in no_fmt


def test_cost_from_route_prices():
    assert claude.cost_usd(ROUTE, {"input_tokens": 1_000_000, "output_tokens": 100_000}) == pytest.approx(3.0)
    # no saved price and unknown model: charged at the high fallback, never "free"
    assert claude.cost_usd(Route("x", "analyse", "anthropic", "m"), {"input_tokens": 10}) == pytest.approx(0.00015)


def test_refusal_is_not_retried_on_same_route():
    with pytest.raises(transport.TransportError) as e:
        claude.parse_response(ROUTE, {"stop_reason": "refusal", "content": []}, 10)
    assert e.value.retryable is False


def _run(coro):
    return asyncio.run(coro)


def test_chat_round_trip_and_400_fallback():
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append({"url": str(request.url), "headers": dict(request.headers), "body": body})
        if "output_config" in body:
            return httpx.Response(400, json={"type": "error", "error": {"message": "Schema is too complex"}})
        return httpx.Response(
            200,
            json={
                "model": "claude-sonnet-5-5",
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": '{"stances": [], "confidence": 0.9}'}],
                "usage": {"input_tokens": 1000, "output_tokens": 200},
            },
        )

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await transport.chat(
                client, NODE, ROUTE, "sk-test", [{"role": "user", "content": "hi"}], Out.model_json_schema()
            )

    res = _run(go())
    assert len(seen) == 2  # first with output_config (400), then prompt-only JSON
    assert seen[0]["url"] == "https://api.anthropic.com/v1/messages"
    assert seen[0]["headers"]["x-api-key"] == "sk-test"
    assert seen[0]["headers"]["anthropic-version"] == claude.ANTHROPIC_VERSION
    assert Out.model_validate(transport.extract_json(res.content)).confidence == 0.9
    assert res.usage["prompt_tokens"] == 1000 and res.usage["completion_tokens"] == 200
    assert res.cost_usd == pytest.approx(0.004)


def test_missing_key_fails_fast_and_embed_is_refused():
    async def go():
        async with httpx.AsyncClient() as client:
            with pytest.raises(transport.TransportError, match="ANTHROPIC_API_KEY"):
                await transport.chat(client, NODE, ROUTE, "", [{"role": "user", "content": "hi"}])
            with pytest.raises(transport.TransportError, match="embeddings"):
                await transport.embed(client, NODE, ROUTE, "sk", ["x"])

    _run(go())


def test_cost_never_unknown_for_claude() -> None:
    from nazariya_core.llm import anthropic as claude
    from nazariya_core.llm.types import Route

    def route(model: str, params: dict) -> Route:
        return Route(id="r", stage="analyse", node_id="anthropic", model=model, priority=1, params=params,
                     is_paid=True, context_window=None, pinned=False, active=True)

    usage = {"input_tokens": 1_000_000, "output_tokens": 1_000_000}
    assert claude.cost_usd(route("claude-sonnet-5-5", {"price_in_per_mtok": 1, "price_out_per_mtok": 2}), usage) == 3
    assert claude.cost_usd(route("claude-sonnet-5-5", {}), usage) == 12  # list price
    assert claude.cost_usd(route("claude-new-x", {"price_in_per_mtok": "nan"}), usage) == 90  # high fallback
