"""Editorial + ops endpoints. JWT (Supabase) + role checks; every write runs with app.actor_id for the audit log."""

from __future__ import annotations

import json
import math
import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncConnection

from nazariya_core.db import as_json, execute, fetch_all, fetch_one, transaction
from nazariya_core.llm import anthropic as claude
from nazariya_core.llm import ollama
from nazariya_core.settings import get_settings

from ..deps import Staff, current_staff, db, require
from ..errors import ApiError
from ..revalidate import revalidate_paths
from ..schemas import (
    ClaimDecision,
    ClaimUpdate,
    ClaudeModel,
    LlmNodeStatus,
    LlmStatus,
    ModeUpdate,
    ModelRouteOut,
    NodeToggle,
    OllamaNodeUpsert,
    OllamaProbe,
    OllamaServerInfo,
    OpenRouterModel,
    PipelineHealth,
    PublishStory,
    ReviewAction,
    ReviewItem,
    RouteUpsert,
    RunRequest,
)

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.get("/me")
async def me(staff: Staff = Depends(current_staff)) -> dict[str, str | None]:
    return {"user_id": staff.user_id, "email": staff.email, "role": staff.role}


# ------------------------------------------------------------------ review queue


@router.get("/review-queue", response_model=list[ReviewItem])
async def review_queue(
    limit: int = Query(25, le=100),
    max_confidence: float | None = Query(None, description="Only items at or below this confidence"),
    _: Staff = Depends(require("reviewer")),
    conn: AsyncConnection = Depends(db),
) -> list[dict[str, Any]]:
    return await fetch_all(
        conn,
        """select an.id::text as analysis_id, a.id::text as article_id, a.title, o.name as outlet, an.model, an.node_id,
                  an.confidence, an.created_at, coalesce((an.raw->'_routing'->>'escalated')::boolean, false) as escalated
           from analyses an join articles a on a.id = an.article_id left join outlets o on o.id = a.outlet_id
           where an.stage = 'analyse' and an.status = 'draft'
             and (cast(:mc as real) is null or an.confidence <= cast(:mc as real))
           order by an.confidence nulls first, an.created_at
           limit :lim""",
        {"lim": limit, "mc": max_confidence},
    )


@router.get("/analyses/{analysis_id}")
async def analysis_detail(
    analysis_id: str, _: Staff = Depends(require("reviewer")), conn: AsyncConnection = Depends(db)
) -> dict[str, Any]:
    an = await fetch_one(
        conn,
        """select an.id::text as id, an.article_id::text as article_id, an.model, an.node_id, an.prompt_version,
                  an.status::text as status, an.confidence, an.raw, an.created_at
           from analyses an where an.id = cast(:id as uuid)""",
        {"id": analysis_id},
    )
    if not an:
        raise ApiError(404, "not_found", "analysis not found")
    an["raw"] = as_json(an["raw"])
    article = await fetch_one(
        conn,
        """select a.id::text as id, a.url, a.title, a.body, a.lang, a.published_at, o.name as outlet
           from articles a left join outlets o on o.id = a.outlet_id where a.id = cast(:id as uuid)""",
        {"id": an["article_id"]},
    )
    stances = await fetch_all(
        conn,
        """select s.party_id::text as party_id, p.slug, p.abbreviation, s.score, s.reasoning, s.evidence
           from stances s join parties p on p.id = s.party_id where s.analysis_id = cast(:id as uuid)""",
        {"id": analysis_id},
    )
    spans = await fetch_all(
        conn,
        """select id::text as id, technique, start_char, end_char, quote, explanation, accepted
           from propaganda_spans where analysis_id = cast(:id as uuid) order by start_char""",
        {"id": analysis_id},
    )
    claims = await fetch_all(
        conn,
        """select id::text as id, text, type::text as type, checkworthiness, verdict::text as verdict,
                  verdict_explanation, status::text as status, suggested_verdict::text as suggested_verdict,
                  suggested_explanation, suggested_confidence, factcheck_status, factcheck_error
           from claims where analysis_id = cast(:id as uuid) order by checkworthiness desc nulls last""",
        {"id": analysis_id},
    )
    for c in claims:
        c["evidence"] = await fetch_all(
            conn,
            """select position, kind, title, snippet, source_url, ref_id as rating, relevance
               from claim_evidence where claim_id = cast(:c as uuid) order by position nulls last""",
            {"c": c["id"]},
        )
    # Other model runs for the same article — shown side by side ("Re-run with…" / compare mode).
    alternatives = await fetch_all(
        conn,
        """select id::text as id, stage, model, node_id, status::text as status, confidence, summary, created_at
           from analyses where article_id = cast(:a as uuid) and id <> cast(:id as uuid) order by created_at desc""",
        {"a": an["article_id"], "id": analysis_id},
    )
    return {"analysis": an, "article": article, "stances": stances, "spans": spans, "claims": claims,
            "alternatives": alternatives}


@router.post("/analyses/{analysis_id}/review")
async def review(analysis_id: str, body: ReviewAction, staff: Staff = Depends(require("reviewer"))) -> dict[str, Any]:
    async with transaction(staff.user_id) as conn:
        an = await fetch_one(
            conn,
            "select article_id::text as article_id, model, status::text as status from analyses where id = cast(:id as uuid)",
            {"id": analysis_id},
        )
        if not an:
            raise ApiError(404, "not_found", "analysis not found")
        corrections = 0
        for sd in body.stances:
            old = await fetch_one(
                conn,
                "select score from stances where analysis_id = cast(:a as uuid) and party_id = cast(:p as uuid)",
                {"a": analysis_id, "p": sd.party_id},
            )
            if old is None or old["score"] != sd.score:
                corrections += 1
            await execute(
                conn,
                """insert into stances (analysis_id, party_id, score, reasoning)
                   values (cast(:a as uuid), cast(:p as uuid), :s, coalesce(:r, 'Set by reviewer'))
                   on conflict (analysis_id, party_id) do update set score = excluded.score,
                     reasoning = coalesce(:r, stances.reasoning)""",
                {"a": analysis_id, "p": sd.party_id, "s": sd.score, "r": sd.reasoning},
            )
        for sp in body.spans:
            if not sp.accepted:
                corrections += 1
            await execute(
                conn,
                "update propaganda_spans set accepted = :acc where id = cast(:id as uuid) and analysis_id = cast(:a as uuid)",
                {"acc": sp.accepted, "id": sp.span_id, "a": analysis_id},
            )
        new_status = "approved" if body.action == "approve" else "rejected"
        await execute(
            conn,
            """update analyses set status = cast(:st as review_status), reviewer_id = cast(:u as uuid), reviewed_at = now(),
                 review_note = :note where id = cast(:id as uuid)""",
            {"st": new_status, "u": staff.user_id, "note": body.note, "id": analysis_id},
        )
        if body.action == "approve":
            # Any other approved analysis of this article is superseded; approve the latest summary alongside.
            await execute(
                conn,
                """update analyses set status = 'superseded' where article_id = cast(:a as uuid) and stage = 'analyse'
                   and status = 'approved' and id <> cast(:id as uuid)""",
                {"a": an["article_id"], "id": analysis_id},
            )
            await execute(
                conn,
                """update analyses set status = 'approved', reviewer_id = cast(:u as uuid), reviewed_at = now()
                   where id = (select id from analyses where article_id = cast(:a as uuid) and stage = 'summarise'
                               order by created_at desc limit 1)""",
                {"a": an["article_id"], "u": staff.user_id},
            )
        # Feed corrections back into smart routing: quality is an EMA of "accepted without edits".
        accepted_clean = 1.0 if (body.action == "approve" and corrections == 0) else 0.0
        await execute(
            conn,
            """insert into model_quality (stage, model, score, samples, corrections)
               values ('analyse', :m, 0.5 * 0.9 + :v * 0.1, 1, :c)
               on conflict (stage, model) do update set
                 score = model_quality.score * 0.9 + :v * 0.1,
                 samples = model_quality.samples + 1,
                 corrections = model_quality.corrections + :c,
                 updated_at = now()""",
            {"m": an["model"], "v": accepted_clean, "c": corrections},
        )
    return {"status": new_status, "corrections": corrections}


@router.patch("/claims/{claim_id}")
async def update_claim(claim_id: str, body: ClaimUpdate, staff: Staff = Depends(require("reviewer"))) -> dict[str, str]:
    async with transaction(staff.user_id) as conn:
        n = await execute(
            conn,
            """update claims set
                 verdict = coalesce(cast(:v as verdict), verdict),
                 verdict_explanation = coalesce(:x, verdict_explanation),
                 status = coalesce(cast(:st as review_status), status),
                 reviewer_id = cast(:u as uuid), reviewed_at = now()
               where id = cast(:id as uuid)""",
            {"v": body.verdict, "x": body.verdict_explanation, "st": body.status, "u": staff.user_id, "id": claim_id},
        )
    if not n:
        raise ApiError(404, "not_found", "claim not found")
    return {"status": "ok"}


@router.post("/claims/{claim_id}/factcheck")
async def run_factcheck(claim_id: str, staff: Staff = Depends(require("reviewer"))) -> dict[str, Any]:
    """Queue the fact-check agent for one claim (manual runs are not counted against the daily auto cap)."""
    from nazariya_worker.app import app as proc_app
    from nazariya_worker.tasks import factcheck_claim

    async with transaction(staff.user_id) as conn:
        n = await execute(
            conn,
            """update claims set factcheck_status = 'queued', factcheck_error = null
               where id = cast(:id as uuid) and factcheck_status not in ('queued', 'running')""",
            {"id": claim_id},
        )
    if not n:
        raise ApiError(409, "already_running", "this claim is already being fact-checked")
    async with proc_app.open_async():
        job_id = await factcheck_claim.defer_async(claim_id=claim_id)
    return {"queued": True, "job_id": job_id}


@router.post("/claims/{claim_id}/decision")
async def decide_claim(claim_id: str, body: ClaimDecision, staff: Staff = Depends(require("reviewer"))) -> dict[str, Any]:
    """Approve or override the agent's suggested verdict; resumes the paused LangGraph run."""
    from nazariya_worker.app import app as proc_app
    from nazariya_worker.tasks import resume_factcheck

    async with transaction() as conn:
        row = await fetch_one(
            conn, "select factcheck_status from claims where id = cast(:id as uuid)", {"id": claim_id}
        )
    if not row:
        raise ApiError(404, "not_found", "claim not found")
    if row["factcheck_status"] != "awaiting_review":
        raise ApiError(409, "not_awaiting_review", f"fact-check status is {row['factcheck_status']}")
    decision = {"approve": body.approve, "verdict": body.verdict, "explanation": body.explanation, "actor_id": staff.user_id}
    async with proc_app.open_async():
        await resume_factcheck.defer_async(claim_id=claim_id, decision=decision)
    return {"status": "resuming"}


@router.get("/stories")
async def admin_stories(
    status: str = Query("open", pattern="^(open|published|hidden)$"),
    limit: int = Query(50, le=200),
    _: Staff = Depends(require("reviewer")),
    conn: AsyncConnection = Depends(db),
) -> list[dict[str, Any]]:
    return await fetch_all(
        conn,
        """select s.id::text as id, s.title, s.neutral_title, s.outlet_count, s.last_seen_at,
                  (select count(*) from story_members m join analyses an on an.article_id = m.article_id
                   where m.story_id = s.id and an.stage = 'analyse' and an.status = 'approved')::int as approved_articles
           from stories s where s.status = cast(:st as story_status) order by s.last_seen_at desc limit :lim""",
        {"st": status, "lim": limit},
    )


@router.post("/stories/{story_id}/publish")
async def publish_story(story_id: str, body: PublishStory, staff: Staff = Depends(require("editor"))) -> dict[str, str]:
    async with transaction(staff.user_id) as conn:
        n = await execute(
            conn,
            """update stories set status = 'published', neutral_title = coalesce(:t, neutral_title)
               where id = cast(:id as uuid)""",
            {"t": body.neutral_title, "id": story_id},
        )
    if not n:
        raise ApiError(404, "not_found", "story not found")
    await revalidate_paths(["/", f"/story/{story_id}", "/up"])
    from nazariya_worker.app import app as proc_app
    from nazariya_worker.tasks import notify_story_published

    async with proc_app.open_async():
        await notify_story_published.defer_async(story_id=story_id)
    return {"status": "published"}


# ------------------------------------------------------------------ smart routing controls


@router.get("/llm/status", response_model=LlmStatus)
async def llm_status(_: Staff = Depends(require("reviewer")), conn: AsyncConnection = Depends(db)) -> dict[str, Any]:
    s = await fetch_one(conn, "select mode::text as mode, paid_cap_usd::float as paid_cap_usd from llm_settings where id = 1")
    spent = await fetch_one(
        conn,
        # Every call's recorded cost counts (free calls cost 0), whatever the route is flagged as now.
        """select coalesce(sum(c.cost_usd), 0)::float as spent from llm_calls c
           where c.created_at >= date_trunc('day', now())""",
    )
    nodes = await fetch_all(
        conn,
        """select id, kind::text as kind, healthy, enabled, privacy_ok, daily_request_quota,
                  case when quota_day = current_date then requests_today else 0 end as requests_today,
                  latency_p50_ms, last_heartbeat_at, base_url, notes from llm_nodes order by id""",
    )
    env_urls = get_settings().ollama_node_urls()
    for n in nodes:
        from_env = n["kind"] == "ollama_local" and n["id"] in env_urls
        n["url_from_env"] = from_env
        n["effective_url"] = ollama.normalize_base_url(env_urls[n["id"]]) if from_env else n["base_url"]
    routes = await fetch_all(
        conn,
        """select r.id::text as id, r.stage, r.node_id, r.model, r.priority, r.params, r.is_paid, r.context_window,
                  r.pinned, r.active, q.score as quality
           from model_routes r left join model_quality q on q.stage = r.stage and q.model = r.model
           order by r.stage, r.priority""",
    )
    for r in routes:
        r["params"] = as_json(r["params"]) or {}
    return {
        "mode": s["mode"] if s else "balanced",
        "paid_cap_usd": s["paid_cap_usd"] if s else 0.0,
        "paid_spent_today_usd": spent["spent"] if spent else 0.0,
        "nodes": nodes,
        "routes": routes,
    }


@router.put("/llm/mode")
async def set_mode(body: ModeUpdate, staff: Staff = Depends(require("data_admin"))) -> dict[str, str]:
    async with transaction(staff.user_id) as conn:
        await execute(
            conn,
            """update llm_settings set mode = cast(:m as routing_mode),
                 paid_cap_usd = coalesce(:cap, paid_cap_usd), updated_at = now() where id = 1""",
            {"m": body.mode, "cap": body.paid_cap_usd},
        )
    return {"mode": body.mode}


# ------------------------------------------------------------------ Ollama on other machines


def _ollama_url(address: str) -> str:
    try:
        return ollama.normalize_base_url(address)
    except ollama.OllamaError as e:
        raise ApiError(422, "bad_address", str(e)) from e


@router.post("/llm/ollama/probe", response_model=OllamaServerInfo)
async def probe_ollama(body: OllamaProbe, _: Staff = Depends(require("data_admin"))) -> dict[str, Any]:
    """Test an address before saving it: lists the models installed on that Ollama server."""
    async with httpx.AsyncClient() as client:
        try:
            return await ollama.list_models(client, _ollama_url(body.address))
        except ollama.OllamaError as e:
            raise ApiError(502, "ollama_unreachable", str(e)) from e


@router.get("/llm/nodes/{node_id}/ollama-models", response_model=OllamaServerInfo)
async def node_ollama_models(
    node_id: str, _: Staff = Depends(require("reviewer")), conn: AsyncConnection = Depends(db)
) -> dict[str, Any]:
    """Models installed on a saved Ollama node (at the URL the router really uses)."""
    node = await fetch_one(conn, "select kind::text as kind, base_url from llm_nodes where id = :id", {"id": node_id})
    if not node:
        raise ApiError(404, "not_found", "node not found")
    if node["kind"] != "ollama_local":
        raise ApiError(409, "not_ollama", "Only local/LAN Ollama nodes can list installed models")
    url = get_settings().ollama_node_urls().get(node_id) or node["base_url"]
    async with httpx.AsyncClient() as client:
        try:
            return await ollama.list_models(client, _ollama_url(url))
        except ollama.OllamaError as e:
            raise ApiError(502, "ollama_unreachable", str(e)) from e


@router.put("/llm/nodes/ollama", response_model=LlmNodeStatus)
async def upsert_ollama_node(body: OllamaNodeUpsert, staff: Staff = Depends(require("data_admin"))) -> dict[str, Any]:
    """Add or update an Ollama server on another PC. The router picks it up within ~30 s."""
    node_id = body.id.strip().lower()
    if not ollama.NODE_ID_RE.match(node_id):
        raise ApiError(422, "bad_id", "Name: lowercase letters, digits, - and _ (max 32), e.g. gpu-pc")
    url = _ollama_url(body.address)
    try:
        ollama.ensure_lan(url)
    except ollama.OllamaError as e:
        raise ApiError(422, "not_lan", str(e)) from e
    if body.privacy_ok and not staff.can("owner"):
        raise ApiError(403, "forbidden", "Only an owner can let a node receive private (internal/admin) text")
    async with transaction(staff.user_id) as conn:
        existing = await fetch_one(conn, "select kind::text as kind from llm_nodes where id = :id", {"id": node_id})
        if existing and existing["kind"] != "ollama_local":
            raise ApiError(409, "name_taken", f"'{node_id}' is a {existing['kind']} node; pick another name")
        await execute(
            conn,
            """insert into llm_nodes (id, kind, base_url, api_key_env, privacy_ok, enabled, notes, healthy)
               values (:id, 'ollama_local', :url, null, :privacy, :enabled, :notes, true)
               on conflict (id) do update set base_url = excluded.base_url, privacy_ok = excluded.privacy_ok,
                 enabled = excluded.enabled, notes = coalesce(excluded.notes, llm_nodes.notes), healthy = true""",
            {"id": node_id, "url": url, "privacy": body.privacy_ok, "enabled": body.enabled, "notes": body.notes},
        )
    return await _node_status(node_id)


@router.put("/llm/nodes/{node_id}/enabled", response_model=LlmNodeStatus)
async def toggle_node(node_id: str, body: NodeToggle, staff: Staff = Depends(require("data_admin"))) -> dict[str, Any]:
    async with transaction(staff.user_id) as conn:
        row = await fetch_one(
            conn, "update llm_nodes set enabled = :e where id = :id returning id", {"e": body.enabled, "id": node_id}
        )
    if not row:
        raise ApiError(404, "not_found", "node not found")
    return await _node_status(node_id)


async def _node_status(node_id: str) -> dict[str, Any]:
    async with transaction() as conn:
        n = await fetch_one(
            conn,
            """select id, kind::text as kind, healthy, enabled, privacy_ok, daily_request_quota,
                      case when quota_day = current_date then requests_today else 0 end as requests_today,
                      latency_p50_ms, last_heartbeat_at, base_url, notes from llm_nodes where id = :id""",
            {"id": node_id},
        )
    assert n is not None
    env_url = get_settings().ollama_node_urls().get(node_id) if n["kind"] == "ollama_local" else None
    n["url_from_env"] = bool(env_url)
    n["effective_url"] = ollama.normalize_base_url(env_url) if env_url else n["base_url"]
    return n


async def _check_paid_route(conn: AsyncConnection, body: RouteUpsert) -> RouteUpsert:
    """Claude is billed per token: its routes are always paid and need valid prices for the spending cap."""
    node = await fetch_one(conn, "select kind::text as kind from llm_nodes where id = :id", {"id": body.node_id})
    if not node:
        raise ApiError(422, "unknown_node", f"No LLM node '{body.node_id}'")
    if node["kind"] == "anthropic":
        try:
            p_in = float(body.params["price_in_per_mtok"])  # type: ignore[arg-type]
            p_out = float(body.params["price_out_per_mtok"])  # type: ignore[arg-type]
        except (KeyError, TypeError, ValueError) as e:
            raise ApiError(422, "prices_required", "Claude routes need price_in_per_mtok and price_out_per_mtok") from e
        if not (math.isfinite(p_in) and math.isfinite(p_out) and p_in >= 0 and p_out >= 0):
            raise ApiError(422, "prices_required", "Prices must be non-negative numbers")
        body = body.model_copy(update={"is_paid": True})
    return body


@router.post("/model-routes", response_model=ModelRouteOut)
async def create_route(body: RouteUpsert, staff: Staff = Depends(require("data_admin"))) -> dict[str, Any]:
    async with transaction(staff.user_id) as conn:
        body = await _check_paid_route(conn, body)
        row = await fetch_one(
            conn,
            """insert into model_routes (stage, node_id, model, priority, params, is_paid, context_window, pinned, active)
               values (:stage, :node, :model, :prio, cast(:params as jsonb), :paid, :ctx, :pinned, :active)
               on conflict (stage, node_id, model) do update set priority = excluded.priority, params = excluded.params,
                 is_paid = excluded.is_paid, context_window = excluded.context_window, pinned = excluded.pinned,
                 active = excluded.active
               returning id::text as id, stage, node_id, model, priority, params, is_paid, context_window, pinned, active""",
            {
                "stage": body.stage, "node": body.node_id, "model": body.model, "prio": body.priority,
                "params": json.dumps(body.params), "paid": body.is_paid, "ctx": body.context_window,
                "pinned": body.pinned, "active": body.active,
            },
        )
    assert row is not None
    row["params"] = as_json(row["params"]) or {}
    return row


@router.put("/model-routes/{route_id}", response_model=ModelRouteOut)
async def update_route(route_id: str, body: RouteUpsert, staff: Staff = Depends(require("data_admin"))) -> dict[str, Any]:
    async with transaction(staff.user_id) as conn:
        body = await _check_paid_route(conn, body)
        if body.pinned:  # one pinned route per stage
            await execute(
                conn, "update model_routes set pinned = false where stage = :s and id <> cast(:id as uuid)",
                {"s": body.stage, "id": route_id},
            )
        row = await fetch_one(
            conn,
            """update model_routes set stage = :stage, node_id = :node, model = :model, priority = :prio,
                 params = cast(:params as jsonb), is_paid = :paid, context_window = :ctx, pinned = :pinned, active = :active
               where id = cast(:id as uuid)
               returning id::text as id, stage, node_id, model, priority, params, is_paid, context_window, pinned, active""",
            {
                "id": route_id, "stage": body.stage, "node": body.node_id, "model": body.model, "prio": body.priority,
                "params": json.dumps(body.params), "paid": body.is_paid, "ctx": body.context_window,
                "pinned": body.pinned, "active": body.active,
            },
        )
    if not row:
        raise ApiError(404, "not_found", "route not found")
    row["params"] = as_json(row["params"]) or {}
    return row


@router.post("/llm/run")
async def run_llm(body: RunRequest, _: Staff = Depends(require("reviewer"))) -> dict[str, Any]:
    """On-demand "Re-run with…" (one model) or compare mode (several). Results arrive as new draft analyses."""
    from nazariya_worker.app import app as proc_app
    from nazariya_worker.tasks import rerun_analysis

    models: list[str | None] = list(body.models) or [None]
    job_ids = []
    async with proc_app.open_async():
        for m in models[:5]:
            job_ids.append(await rerun_analysis.defer_async(article_id=body.article_id, model=m, node=body.node))
    return {"queued": len(job_ids), "job_ids": job_ids}


_OR_CACHE: dict[str, Any] = {"at": 0.0, "models": []}


@router.get("/openrouter/models", response_model=list[OpenRouterModel])
async def openrouter_models(
    free_only: bool = False, q: str | None = None, _: Staff = Depends(require("reviewer"))
) -> list[dict[str, Any]]:
    """Live OpenRouter catalog for the admin model picker (cached 1 h)."""
    if time.time() - _OR_CACHE["at"] > 3600:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get("https://openrouter.ai/api/v1/models")
            resp.raise_for_status()
            out = []
            for m in resp.json().get("data", []):
                pricing = m.get("pricing") or {}
                p_in = float(pricing.get("prompt") or 0) * 1_000_000
                p_out = float(pricing.get("completion") or 0) * 1_000_000
                out.append({
                    "id": m["id"], "name": m.get("name", m["id"]), "context_length": m.get("context_length"),
                    "prompt_price_per_mtok": p_in, "completion_price_per_mtok": p_out,
                    "is_free": m["id"].endswith(":free") or (p_in == 0 and p_out == 0),
                })
            _OR_CACHE.update(at=time.time(), models=out)
    models: list[dict[str, Any]] = _OR_CACHE["models"]
    if free_only:
        models = [m for m in models if m["is_free"]]
    if q:
        ql = q.lower()
        models = [m for m in models if ql in m["id"].lower() or ql in m["name"].lower()]
    return models


_CLAUDE_CACHE: dict[str, Any] = {"at": 0.0, "models": []}


@router.get("/anthropic/models", response_model=list[ClaudeModel])
async def anthropic_models(
    _: Staff = Depends(require("reviewer")), conn: AsyncConnection = Depends(db)
) -> list[dict[str, Any]]:
    """Claude models available to ANTHROPIC_API_KEY, for the admin picker (cached 1 h)."""
    if time.time() - _CLAUDE_CACHE["at"] > 3600:
        node = await fetch_one(conn, "select base_url, api_key_env from llm_nodes where id = 'anthropic'")
        if not node:
            raise ApiError(409, "no_claude_node", "The 'anthropic' LLM node is missing: run the migrations")
        key = get_settings().api_key_for(node["api_key_env"])
        if not key:
            raise ApiError(409, "no_claude_key", f"Set {node['api_key_env']} in .env and restart the API")
        async with httpx.AsyncClient() as client:
            try:
                models = await claude.list_models(client, node["base_url"], key)
            except claude.TransportError as e:
                raise ApiError(502, "claude_unreachable", str(e)) from e
        _CLAUDE_CACHE.update(at=time.time(), models=models)
    return list(_CLAUDE_CACHE["models"])


# ------------------------------------------------------------------ pipeline health


@router.get("/pipeline/health", response_model=PipelineHealth)
async def pipeline_health(_: Staff = Depends(require("reviewer")), conn: AsyncConnection = Depends(db)) -> dict[str, Any]:
    by_status = await fetch_all(conn, "select status::text as s, count(*)::int as n from articles group by 1")
    failing = await fetch_all(
        conn,
        """select url, consecutive_failures, last_error, last_ok_at from feeds
           where consecutive_failures > 0 or not verified order by consecutive_failures desc limit 50""",
    )
    try:
        jobs = await fetch_all(
            conn,
            "select queue_name || ':' || status::text as k, count(*)::int as n from procrastinate_jobs group by 1",
        )
    except Exception:  # noqa: BLE001 — procrastinate schema not applied yet
        jobs = []
    calls = await fetch_all(
        conn,
        """select node_id || ':' || case when ok then 'ok' else 'error' end as k, count(*)::int as n
           from llm_calls where created_at >= date_trunc('day', now()) group by 1""",
    )
    loader_runs = await fetch_all(
        conn,
        """select distinct on (loader) loader, started_at, finished_at, ok, rows_written, unmatched, message, source
           from loader_runs order by loader, started_at desc""",
    )
    return {
        "loader_runs": loader_runs,
        "articles_by_status": {r["s"]: r["n"] for r in by_status},
        "failing_feeds": failing,
        "jobs_by_queue_status": {r["k"]: r["n"] for r in jobs},
        "llm_calls_today": {r["k"]: r["n"] for r in calls},
    }
