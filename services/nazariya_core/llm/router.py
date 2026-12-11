"""LLMRouter: the single entry point for every model call.

- Loads nodes / routes / quality scores / settings from Postgres (hot-reloaded every ~30 s).
- Picks candidates with the smart selector, tries them in order (fallback chain).
- Validates structured output with Pydantic; one repair retry per route, then the next route.
- Escalates to the best-quality route on low confidence (caller decides the threshold).
- Tracks per-node daily quotas, logs every call to `llm_calls`, caches identical requests.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ..db import as_json, execute, fetch_all, fetch_one, transaction
from ..logging import get_logger
from ..prompts import Prompt
from ..settings import get_settings
from . import ollama, transport
from .selector import escalation_candidates, estimate_tokens, select_candidates
from .types import Candidate, Node, NoRouteError, Privacy, Route, RouteRequest, RoutingSettings

log = get_logger(__name__)
T = TypeVar("T", bound=BaseModel)


@dataclass
class RouterState:
    nodes: dict[str, Node]
    routes: list[Route]
    quality: dict[tuple[str, str], float]
    settings: RoutingSettings
    loaded_at: float


@dataclass
class RunResult:
    output: Any
    model: str
    node_id: str
    routing_reason: str
    cached: bool = False
    escalated: bool = False


class LLMRouter:
    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self.settings = get_settings()
        self.http = http or httpx.AsyncClient()
        self._state: RouterState | None = None

    async def aclose(self) -> None:
        await self.http.aclose()

    # ------------------------------------------------------------------ state

    async def state(self, *, force: bool = False) -> RouterState:
        ttl = self.settings.llm_routes_ttl_seconds
        if force or self._state is None or time.monotonic() - self._state.loaded_at > ttl:
            self._state = await self._load_state()
        return self._state

    async def _load_state(self) -> RouterState:
        local_urls = self.settings.ollama_node_urls()
        async with transaction() as conn:
            node_rows = await fetch_all(
                conn,
                """select id, kind::text as kind, base_url, api_key_env, privacy_ok, daily_request_quota,
                          case when quota_day = current_date then requests_today else 0 end as requests_today,
                          healthy, enabled, latency_p50_ms
                   from llm_nodes""",
            )
            route_rows = await fetch_all(
                conn,
                """select id::text as id, stage, node_id, model, priority, params, is_paid, context_window, pinned, active
                   from model_routes where active""",
            )
            quality_rows = await fetch_all(conn, "select stage, model, score from model_quality")
            s = await fetch_one(conn, "select mode::text as mode, paid_cap_usd, weights from llm_settings where id = 1")
            spent = await fetch_one(
                conn,
                # Every call's recorded cost counts (free calls cost 0): flipping a route's is_paid flag
                # afterwards can't hide spend already made.
                """select coalesce(sum(c.cost_usd), 0) as spent from llm_calls c
                   where c.created_at >= date_trunc('day', now())""",
            )
        nodes: dict[str, Node] = {}
        for r in node_rows:
            base_url = r["base_url"]
            # Local node URLs can be overridden per machine via OLLAMA_NODES (IPs differ per LAN).
            if r["kind"] == "ollama_local" and r["id"] in local_urls:
                try:
                    base_url = ollama.normalize_base_url(local_urls[r["id"]])
                except ollama.OllamaError:
                    log.warning("bad_ollama_nodes_entry", node=r["id"], value=local_urls[r["id"]])
            elif r["kind"] == "ollama_local" and not ollama.is_lan_url(base_url):
                # Saved addresses must be LAN IPs (the admin enforces it; this also covers rows edited by hand).
                log.warning("ollama_node_not_lan", node=r["id"], base_url=base_url)
                r = {**r, "enabled": False}
            nodes[r["id"]] = Node(**{**r, "base_url": base_url})
        routes = [Route(**{**r, "params": as_json(r["params"]) or {}}) for r in route_rows]
        quality = {(r["stage"], r["model"]): float(r["score"]) for r in quality_rows}
        cap = min(float(s["paid_cap_usd"]), self.settings.llm_paid_cap_usd) if s else 0.0
        settings = RoutingSettings(
            mode=(s["mode"] if s else "balanced"),
            paid_cap_usd=cap,
            paid_spent_today_usd=float(spent["spent"]) if spent else 0.0,
            weights=(as_json(s["weights"]) if s else {}) or {"quality": 1.0, "latency": 0.2, "quota": 0.5},
        )
        return RouterState(nodes=nodes, routes=routes, quality=quality, settings=settings, loaded_at=time.monotonic())

    # ------------------------------------------------------------------ public API

    async def run(
        self,
        prompt: Prompt,
        *,
        stage: str,
        values: dict[str, str],
        schema: type[T] | None = None,
        privacy: Privacy = "public",
        difficulty: float = 0.5,
        force_model: str | None = None,
        force_node: str | None = None,
        mode: str | None = None,
        use_cache: bool = True,
        max_attempts: int = 3,
    ) -> RunResult:
        messages = prompt.messages(**values)
        schema_json = schema.model_json_schema() if schema else None
        if schema_json is not None:
            messages[0] = {
                "role": "system",
                "content": messages[0]["content"] + "\n\nJSON schema:\n" + json.dumps(schema_json, ensure_ascii=False),
            }
        on_demand = bool(force_model or force_node)
        cache_key = self._cache_key(stage, prompt.ref, messages) if (use_cache and not on_demand) else None
        if cache_key:
            hit = await self._cache_get(cache_key)
            if hit is not None:
                out = schema.model_validate(hit["output"]) if schema else hit["output"]
                return RunResult(output=out, model=hit["model"], node_id=hit["node_id"], routing_reason="cache", cached=True)

        st = await self.state()
        req = RouteRequest(
            stage=stage,
            privacy=privacy,
            input_tokens=estimate_tokens(" ".join(m["content"] for m in messages)),
            difficulty=difficulty,
            force_model=force_model,
            force_node=force_node,
            mode=mode,  # type: ignore[arg-type]
        )
        candidates = select_candidates(req, st.routes, st.nodes, st.quality, st.settings)
        errors: list[str] = []
        for cand in candidates[:max_attempts]:
            result = await self._try_candidate(cand, messages, schema, schema_json, prompt.ref, privacy)
            if isinstance(result, RunResult):
                if cache_key:
                    await self._cache_put(cache_key, result)
                return result
            errors.append(f"{cand.node.id}/{cand.route.model}: {result}")
        raise NoRouteError(stage, {"attempts": " | ".join(errors) or "none"})

    async def escalate(
        self,
        prompt: Prompt,
        *,
        stage: str,
        values: dict[str, str],
        schema: type[T] | None,
        privacy: Privacy = "public",
        already_used: set[str],
    ) -> RunResult:
        """Re-run on the best-quality route not yet used (low confidence / model disagreement)."""
        st = await self.state()
        messages = prompt.messages(**values)
        schema_json = schema.model_json_schema() if schema else None
        req = RouteRequest(stage=stage, privacy=privacy, input_tokens=estimate_tokens(str(values)))
        for cand in escalation_candidates(req, st.routes, st.nodes, st.quality, st.settings, already_used=already_used)[:2]:
            result = await self._try_candidate(cand, messages, schema, schema_json, prompt.ref, privacy, escalated=True)
            if isinstance(result, RunResult):
                result.escalated = True
                return result
        raise NoRouteError(stage, {"escalation": "no better route available"})

    async def embed(self, texts: list[str], *, privacy: Privacy = "public") -> tuple[list[list[float]], str]:
        st = await self.state()
        req = RouteRequest(stage="embed", privacy=privacy, input_tokens=sum(estimate_tokens(t) for t in texts))
        last_error = ""
        for cand in select_candidates(req, st.routes, st.nodes, st.quality, st.settings)[:2]:
            started = time.monotonic()
            try:
                vecs = await transport.embed(self.http, cand.node, cand.route, self._key(cand.node), texts)
            except transport.TransportError as e:
                last_error = str(e)
                await self._record(cand, "embed", None, privacy, ok=False, error=last_error, started=started)
                continue
            await self._record(cand, "embed", None, privacy, ok=True, error=None, started=started)
            return vecs, cand.route.model
        raise NoRouteError("embed", {"attempts": last_error})

    async def heartbeat(self) -> dict[str, str]:
        """Ping every enabled node; update health + latency. Run every minute by the worker."""
        st = await self.state(force=True)
        report: dict[str, str] = {}
        async with transaction() as conn:
            for node in st.nodes.values():
                if not node.enabled:
                    continue
                try:
                    ms = await transport.ping(self.http, node, self._key(node))
                    await execute(
                        conn,
                        """update llm_nodes set healthy = true, last_heartbeat_at = now(),
                           latency_p50_ms = coalesce((latency_p50_ms * 4 + :ms) / 5, :ms) where id = :id""",
                        {"ms": ms, "id": node.id},
                    )
                    report[node.id] = f"ok {ms} ms"
                except transport.TransportError as e:
                    await execute(conn, "update llm_nodes set healthy = false where id = :id", {"id": node.id})
                    report[node.id] = f"down: {e}"
        self._state = None
        return report

    # ------------------------------------------------------------------ internals

    async def _try_candidate(
        self,
        cand: Candidate,
        messages: list[dict[str, str]],
        schema: type[T] | None,
        schema_json: dict[str, Any] | None,
        prompt_ref: str,
        privacy: Privacy,
        *,
        escalated: bool = False,
    ) -> RunResult | str:
        """Returns a RunResult on success, or an error string to try the next candidate."""
        attempt_messages = list(messages)
        for attempt in range(2):  # original + one repair retry
            started = time.monotonic()
            try:
                res = await transport.chat(self.http, cand.node, cand.route, self._key(cand.node), attempt_messages, schema_json)
            except transport.TransportError as e:
                await self._record(cand, prompt_ref, None, privacy, ok=False, error=str(e), started=started)
                if e.status == 429:
                    await self._exhaust_quota(cand.node.id)
                return str(e)
            await self._bump_quota(cand.node.id)
            if schema is None:
                await self._record(cand, prompt_ref, res, privacy, ok=True, error=None, started=started)
                return RunResult(res.content, res.model_used, cand.node.id, cand.reason, escalated=escalated)
            try:
                parsed = schema.model_validate(transport.extract_json(res.content))
            except (ValidationError, json.JSONDecodeError, ValueError) as e:
                err = f"invalid output: {str(e)[:300]}"
                await self._record(cand, prompt_ref, res, privacy, ok=False, error=err, started=started)
                if attempt == 0:
                    attempt_messages = [
                        *messages,
                        {"role": "assistant", "content": res.content[:4000]},
                        {"role": "user", "content": f"That output was invalid ({err}). Reply with corrected JSON only."},
                    ]
                    continue
                return err
            await self._record(cand, prompt_ref, res, privacy, ok=True, error=None, started=started)
            return RunResult(parsed, res.model_used, cand.node.id, cand.reason, escalated=escalated)
        return "exhausted repair attempts"

    def _key(self, node: Node) -> str:
        return self.settings.api_key_for(node.api_key_env)

    @staticmethod
    def _cache_key(stage: str, prompt_ref: str, messages: list[dict[str, str]]) -> str:
        raw = json.dumps([stage, prompt_ref, messages], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(raw.encode()).hexdigest()

    async def _cache_get(self, key: str) -> dict[str, Any] | None:
        async with transaction() as conn:
            row = await fetch_one(conn, "select output from llm_cache where cache_key = :k", {"k": key})
        return as_json(row["output"]) if row else None

    async def _cache_put(self, key: str, result: RunResult) -> None:
        out = result.output.model_dump() if isinstance(result.output, BaseModel) else result.output
        payload = {"output": out, "model": result.model, "node_id": result.node_id}
        async with transaction() as conn:
            await execute(
                conn,
                "insert into llm_cache (cache_key, output) values (:k, cast(:o as jsonb)) on conflict do nothing",
                {"k": key, "o": json.dumps(payload, ensure_ascii=False)},
            )

    async def _bump_quota(self, node_id: str) -> None:
        async with transaction() as conn:
            await execute(
                conn,
                """update llm_nodes set
                     requests_today = case when quota_day = current_date then requests_today + 1 else 1 end,
                     quota_day = current_date
                   where id = :id""",
                {"id": node_id},
            )

    async def _exhaust_quota(self, node_id: str) -> None:
        """Provider said 429: treat today's quota as spent so the selector routes elsewhere."""
        async with transaction() as conn:
            await execute(
                conn,
                """update llm_nodes set requests_today = coalesce(daily_request_quota, requests_today),
                   quota_day = current_date where id = :id and daily_request_quota is not null""",
                {"id": node_id},
            )
        self._state = None

    async def _record(
        self,
        cand: Candidate,
        prompt_ref: str,
        res: transport.ChatResult | None,
        privacy: Privacy,
        *,
        ok: bool,
        error: str | None,
        started: float,
    ) -> None:
        usage = res.usage if res else {}
        try:
            async with transaction() as conn:
                await execute(
                    conn,
                    """insert into llm_calls (stage, node_id, model, route_id, routing_reason, prompt_version, privacy,
                                              input_tokens, output_tokens, cost_usd, latency_ms, ok, error)
                       values (:stage, :node, :model, cast(:route as uuid), :reason, :pv, cast(:privacy as privacy_class),
                               :in_t, :out_t, :cost, :lat, :ok, :err)""",
                    {
                        "stage": cand.route.stage,
                        "node": cand.node.id,
                        "model": res.model_used if res else cand.route.model,
                        "route": cand.route.id,
                        "reason": cand.reason,
                        "pv": prompt_ref,
                        "privacy": privacy,
                        "in_t": usage.get("prompt_tokens"),
                        "out_t": usage.get("completion_tokens"),
                        "cost": res.cost_usd if res else None,
                        "lat": int((time.monotonic() - started) * 1000),
                        "ok": ok,
                        "err": error,
                    },
                )
        except Exception:  # logging must never break the pipeline
            log.warning("llm_call_record_failed", exc_info=True)
