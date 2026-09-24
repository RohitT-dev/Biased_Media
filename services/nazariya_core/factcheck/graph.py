"""Fact-check agent (LangGraph).

    gather_factchecks ─┬─▶ judge                        (strong existing fact-check match)
                       ├─▶ stats  ─▶ judge              (statistical claims → our metric tables)
                       ├─▶ legal  ─▶ judge              (legal claims → Constitution + Acts)
                       └─▶ corpus ─▶ judge              (events/quotes → other outlets + PIB)
    judge ─▶ save_suggestion ─▶ review (interrupt: editor decides) ─▶ finalize

The run pauses at `review` until an editor approves/overrides in the admin; the Postgres checkpointer keeps the
state across worker restarts. Side effects happen in `save_suggestion`/`finalize`, never in the interrupting node
(LangGraph re-runs that node on resume).
"""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from typing import Any, TypedDict

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from ..db import execute, fetch_one, transaction, vector_literal
from ..llm import NoRouteError
from ..llm.router import LLMRouter
from ..logging import get_logger
from ..prompts import FACTCHECK_JUDGE, FACTCHECK_PLAN
from ..schemas import JudgeOut, StatPlan
from ..settings import get_settings
from . import sources
from .logic import Evidence, apply_evidence_guard, choose_route, rank_evidence

log = get_logger(__name__)


class FactState(TypedDict, total=False):
    claim_id: str
    claim_text: str
    claim_type: str
    article_id: str
    title: str
    outlet: str
    published: str | None
    lang: str
    embedding: list[float] | None
    evidence: list[dict[str, Any]]
    route: str
    decision: dict[str, Any]
    judge_model: str
    review: dict[str, Any]


def _ev(items: list[dict[str, Any]]) -> list[Evidence]:
    return [Evidence(**i) for i in items]


def build_graph(router: LLMRouter, http: httpx.AsyncClient) -> StateGraph:
    async def gather_factchecks(state: FactState) -> dict[str, Any]:
        claim = state["claim_text"]
        embedding: list[float] | None = None
        try:
            vecs, _ = await router.embed([claim])
            embedding = vecs[0]
        except NoRouteError:
            log.info("factcheck_no_embedding", claim_id=state["claim_id"])
        async with transaction() as conn:
            hits = await sources.google_factchecks(http, conn, claim, state.get("lang") or "en")
            hits += await sources.local_factchecks(conn, embedding, claim)
        await _embed_new_refs(router, hits)
        return {"embedding": embedding, "evidence": [asdict(h) for h in hits]}

    def route(state: FactState) -> str:
        r = choose_route(state.get("claim_type") or "other", _ev(state.get("evidence", [])))
        return r

    async def stats(state: FactState) -> dict[str, Any]:
        try:
            plan_res = await router.run(
                FACTCHECK_PLAN, stage="factcheck_plan", values={"claim": state["claim_text"], "title": state.get("title", "")},
                schema=StatPlan, difficulty=0.2,
            )
            plan: StatPlan = plan_res.output
        except NoRouteError:
            plan = StatPlan(metric_terms=[w for w in state["claim_text"].split() if len(w) > 4][:4])
        async with transaction() as conn:
            found = await sources.stats_evidence(conn, plan)
            found += await sources.corpus_evidence(
                conn, state["claim_text"], state.get("embedding"), state["article_id"], _dt(state.get("published"))
            )
        return {"evidence": state.get("evidence", []) + [asdict(e) for e in found], "route": "stats"}

    async def legal(state: FactState) -> dict[str, Any]:
        async with transaction() as conn:
            found = await sources.legal_evidence(conn, state["claim_text"], state.get("embedding"))
        return {"evidence": state.get("evidence", []) + [asdict(e) for e in found], "route": "legal"}

    async def corpus(state: FactState) -> dict[str, Any]:
        async with transaction() as conn:
            found = await sources.corpus_evidence(
                conn, state["claim_text"], state.get("embedding"), state["article_id"], _dt(state.get("published"))
            )
        return {"evidence": state.get("evidence", []) + [asdict(e) for e in found], "route": "corpus"}

    async def judge(state: FactState) -> dict[str, Any]:
        evidence = rank_evidence(_ev(state.get("evidence", [])))
        if not evidence:
            decision = apply_evidence_guard("unverifiable", "We could not find evidence about this claim.", [], 0.2, 0)
            return {"evidence": [], "decision": asdict(decision), "judge_model": "none"}
        listing = "\n".join(e.as_prompt_line(i + 1) for i, e in enumerate(evidence))
        result = await router.run(
            FACTCHECK_JUDGE,
            stage="factcheck_judge",
            values={
                "claim": state["claim_text"],
                "claim_type": state.get("claim_type") or "other",
                "title": state.get("title", ""),
                "outlet": state.get("outlet", ""),
                "published": state.get("published") or "unknown date",
                "evidence": listing,
            },
            schema=JudgeOut,
            difficulty=0.8,  # verdicts are quality-critical
        )
        out: JudgeOut = result.output
        decision = apply_evidence_guard(out.verdict, out.explanation, out.evidence_ids, out.confidence, len(evidence))
        return {"evidence": [asdict(e) for e in evidence], "decision": asdict(decision), "judge_model": result.model}

    async def save_suggestion(state: FactState) -> dict[str, Any]:
        d = state["decision"]
        async with transaction() as conn:
            await execute(conn, "delete from claim_evidence where claim_id = cast(:c as uuid)", {"c": state["claim_id"]})
            for i, e in enumerate(state.get("evidence", []), start=1):
                await execute(
                    conn,
                    """insert into claim_evidence (claim_id, kind, title, snippet, source_url, ref_id, position, relevance)
                       values (cast(:c as uuid), :k, :t, :s, :u, :r, :p, :rel)""",
                    {"c": state["claim_id"], "k": e["kind"], "t": e["title"], "s": e["snippet"][:2000],
                     "u": e.get("source_url"), "r": e.get("rating") or e.get("ref_id"), "p": i, "rel": e.get("relevance")},
                )
            await execute(
                conn,
                """update claims set suggested_verdict = cast(:v as verdict), suggested_explanation = :x,
                     suggested_confidence = :conf, factcheck_status = 'awaiting_review', factchecked_at = now(),
                     factcheck_error = null
                   where id = cast(:c as uuid)""",
                {"v": d["verdict"], "x": d["explanation"], "conf": d["confidence"], "c": state["claim_id"]},
            )
        return {}

    def review(state: FactState) -> dict[str, Any]:
        # Pauses the run. Resumed from the admin with {"verdict", "explanation", "approve"}.
        decision = interrupt({"claim_id": state["claim_id"], "suggestion": state["decision"]})
        return {"review": decision}

    async def finalize(state: FactState) -> dict[str, Any]:
        rv = state.get("review") or {}
        suggested = state["decision"]["verdict"]
        verdict = rv.get("verdict") or suggested
        approve = bool(rv.get("approve", True))
        async with transaction(rv.get("actor_id")) as conn:
            await execute(
                conn,
                """update claims set verdict = cast(:v as verdict), verdict_explanation = :x,
                     status = cast(:st as review_status), factcheck_status = 'done',
                     reviewer_id = cast(:u as uuid), reviewed_at = now()
                   where id = cast(:c as uuid)""",
                {"v": verdict, "x": rv.get("explanation") or state["decision"]["explanation"],
                 "st": "approved" if approve else "rejected", "u": rv.get("actor_id"), "c": state["claim_id"]},
            )
            if state.get("judge_model") and state["judge_model"] != "none":
                accepted = 1.0 if (approve and verdict == suggested) else 0.0
                await execute(
                    conn,
                    """insert into model_quality (stage, model, score, samples, corrections)
                       values ('factcheck_judge', :m, 0.45 + :v * 0.1, 1, :c)
                       on conflict (stage, model) do update set score = model_quality.score * 0.9 + :v * 0.1,
                         samples = model_quality.samples + 1, corrections = model_quality.corrections + :c,
                         updated_at = now()""",
                    {"m": state["judge_model"], "v": accepted, "c": 0 if accepted else 1},
                )
        return {}

    g = StateGraph(FactState)
    g.add_node("gather_factchecks", gather_factchecks)
    g.add_node("stats", stats)
    g.add_node("legal", legal)
    g.add_node("corpus", corpus)
    g.add_node("judge", judge)
    g.add_node("save_suggestion", save_suggestion)
    g.add_node("review", review)
    g.add_node("finalize", finalize)
    g.add_edge(START, "gather_factchecks")
    g.add_conditional_edges(
        "gather_factchecks", route, {"judge": "judge", "stats": "stats", "legal": "legal", "corpus": "corpus"}
    )
    for n in ("stats", "legal", "corpus"):
        g.add_edge(n, "judge")
    g.add_edge("judge", "save_suggestion")
    g.add_edge("save_suggestion", "review")
    g.add_edge("review", "finalize")
    g.add_edge("finalize", END)
    return g


async def _embed_new_refs(router: LLMRouter, hits: list[Evidence]) -> None:
    """Embed newly cached fact-checks so future claims can match them locally (saves API calls)."""
    urls = [h.source_url for h in hits if h.source_url]
    if not urls:
        return
    async with transaction() as conn:
        rows = [
            r
            for u in urls
            if (r := await fetch_one(conn, "select url, claim_text from factcheck_refs where url = :u and embedding is null", {"u": u}))
        ]
    if not rows:
        return
    try:
        vecs, _ = await router.embed([r["claim_text"] for r in rows])
    except NoRouteError:
        return
    async with transaction() as conn:
        for r, v in zip(rows, vecs, strict=False):
            await execute(
                conn, "update factcheck_refs set embedding = cast(:v as halfvec) where url = :u",
                {"v": vector_literal(v), "u": r["url"]},
            )


def _dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


@asynccontextmanager
async def _compiled(router: LLMRouter, http: httpx.AsyncClient):  # type: ignore[no-untyped-def]
    async with AsyncPostgresSaver.from_conn_string(get_settings().database_url) as saver:
        yield build_graph(router, http).compile(checkpointer=saver)


async def setup_checkpointer() -> None:
    """Create LangGraph's checkpoint tables (run once: `nazariya setup-agents`)."""
    async with AsyncPostgresSaver.from_conn_string(get_settings().database_url) as saver:
        await saver.setup()


async def start_factcheck(claim_id: str, router: LLMRouter, http: httpx.AsyncClient) -> str:
    """Run the agent until it pauses for editor review. Returns the thread id."""
    async with transaction() as conn:
        row = await fetch_one(
            conn,
            """select c.id::text as claim_id, c.text as claim_text, c.type::text as claim_type, a.id::text as article_id,
                      a.title, o.name as outlet, a.published_at, a.lang
               from claims c join articles a on a.id = c.article_id left join outlets o on o.id = a.outlet_id
               where c.id = cast(:id as uuid)""",
            {"id": claim_id},
        )
        if not row:
            raise ValueError(f"claim {claim_id} not found")
        thread_id = f"claim:{claim_id}:{uuid.uuid4().hex[:8]}"
        await execute(
            conn,
            "update claims set factcheck_status = 'running', factcheck_thread_id = :t where id = cast(:id as uuid)",
            {"t": thread_id, "id": claim_id},
        )
    state: FactState = {
        "claim_id": row["claim_id"],
        "claim_text": row["claim_text"],
        "claim_type": row["claim_type"],
        "article_id": row["article_id"],
        "title": row["title"] or "",
        "outlet": row["outlet"] or "",
        "published": row["published_at"].isoformat() if row["published_at"] else None,
        "lang": row["lang"] or "en",
        "evidence": [],
    }
    try:
        async with _compiled(router, http) as graph:
            await graph.ainvoke(state, {"configurable": {"thread_id": thread_id}})
    except Exception as e:
        async with transaction() as conn:
            await execute(
                conn,
                "update claims set factcheck_status = 'failed', factcheck_error = :e where id = cast(:id as uuid)",
                {"e": str(e)[:500], "id": claim_id},
            )
        raise
    return thread_id


async def resume_factcheck(claim_id: str, decision: dict[str, Any], router: LLMRouter, http: httpx.AsyncClient) -> None:
    """Resume a paused run with the editor's decision: {"verdict", "explanation", "approve", "actor_id"}."""
    async with transaction() as conn:
        row = await fetch_one(
            conn, "select factcheck_thread_id from claims where id = cast(:id as uuid)", {"id": claim_id}
        )
    if not row or not row["factcheck_thread_id"]:
        raise ValueError("no paused fact-check for this claim")
    async with _compiled(router, http) as graph:
        await graph.ainvoke(Command(resume=json.loads(json.dumps(decision))), {"configurable": {"thread_id": row["factcheck_thread_id"]}})
