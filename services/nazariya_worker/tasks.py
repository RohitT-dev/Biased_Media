"""Pipeline tasks. Every task is idempotent: it reads state from Postgres, writes its output, defers the next step.

discover → fetch → process (normalise, dedupe, geotag) → triage (local) → embed+cluster (local)
                                                             ↘ analyse (cloud, smart-routed) + summarise (Ollama Cloud)
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from procrastinate import RetryStrategy
from procrastinate.exceptions import AlreadyEnqueued

from nazariya_core.db import execute, fetch_all, fetch_one, transaction, vector_literal
from nazariya_core.llm import NoRouteError, estimate_difficulty
from nazariya_core.llm.router import LLMRouter
from nazariya_core.logging import configure_logging, get_logger
from nazariya_core.matching import Gazetteer, GeoName, PartyMatcher, PartyName
from nazariya_core.net import BlockedURLError, FetchError, SafeFetcher
from nazariya_core.prompts import ANALYSE, SUMMARISE, TRIAGE
from nazariya_core.schemas import ArticleAnalysis, SummaryOut, TriageResult, locate_quote
from nazariya_core.settings import get_settings
from nazariya_core.text import excerpt, guess_lang, minhash
from nazariya_core.urls import domain_of, normalize_url, url_hash

from .app import app
from .stages.dedupe import Prior, find_duplicate
from .stages.discover import parse_feed
from .stages.extract import ExtractionEmpty, extract_article
from .stages.gnews import GNewsDecodeError, GNewsDecoder, is_gnews_url

configure_logging()
log = get_logger(__name__)

NETWORK_RETRY = RetryStrategy(max_attempts=5, exponential_wait=10, retry_exceptions={FetchError, ConnectionError})
LLM_RETRY = RetryStrategy(max_attempts=4, exponential_wait=30, retry_exceptions={NoRouteError})

CLUSTER_MAX_DISTANCE = 0.18       # cosine distance for "same story"
CLUSTER_WINDOW = timedelta(hours=48)
ESCALATE_BELOW_CONFIDENCE = 0.45
BODY_CHARS_FOR_LLM = 12_000

# One shared fetcher + router per worker process (rate limits and HTTP pools are per process).
_fetcher: SafeFetcher | None = None
_router: LLMRouter | None = None


def fetcher() -> SafeFetcher:
    global _fetcher
    if _fetcher is None:
        _fetcher = SafeFetcher()
    return _fetcher


def router() -> LLMRouter:
    global _router
    if _router is None:
        _router = LLMRouter()
    return _router


async def _defer(task: Any, lock: str, **kwargs: Any) -> None:
    try:
        await task.configure(queueing_lock=lock).defer_async(**kwargs)
    except AlreadyEnqueued:
        pass


# --------------------------------------------------------------------------- discover


@app.periodic(cron="*/5 * * * *")
@app.task(queue="io", name="poll_due_feeds")
async def poll_due_feeds(timestamp: int) -> int:
    """Every 5 min: enqueue each feed whose poll interval has elapsed."""
    async with transaction() as conn:
        feeds = await fetch_all(
            conn,
            """select id::text as id from feeds
               where active and (last_polled_at is null
                     or last_polled_at < now() - make_interval(mins => poll_minutes))
               order by last_polled_at nulls first limit 200""",
        )
    for f in feeds:
        await _defer(poll_feed, f"feed:{f['id']}", feed_id=f["id"])
    return len(feeds)


@app.task(queue="io", name="poll_feed", retry=NETWORK_RETRY)
async def poll_feed(feed_id: str) -> int:
    async with transaction() as conn:
        feed = await fetch_one(
            conn,
            "select id::text as id, url, kind::text as kind, outlet_id::text as outlet_id, state_code from feeds where id = cast(:id as uuid)",
            {"id": feed_id},
        )
        outlets = await fetch_all(conn, "select id::text as id, domain from outlets")
    if not feed:
        return 0
    outlet_by_domain = {o["domain"]: o["id"] for o in outlets}
    try:
        res = await fetcher().get(feed["url"])
        items = parse_feed(res.text, kind=feed["kind"])
    except (FetchError, BlockedURLError) as e:
        async with transaction() as conn:
            await execute(
                conn,
                """update feeds set last_polled_at = now(), consecutive_failures = consecutive_failures + 1,
                   last_error = :err, active = (consecutive_failures + 1) < 20 where id = cast(:id as uuid)""",
                {"id": feed_id, "err": str(e)[:500]},
            )
        if isinstance(e, FetchError) and e.retryable:
            raise
        return 0

    new_ids: list[str] = []
    async with transaction() as conn:
        for it in items:
            outlet_id = feed["outlet_id"]
            if it.source_domain:  # Google News: attribute to the real publisher when we track it
                outlet_id = outlet_by_domain.get(it.source_domain, outlet_id)
            row = await fetch_one(
                conn,
                """insert into articles (outlet_id, feed_id, url, url_hash, title, feed_summary, published_at)
                   values (cast(:outlet as uuid), cast(:feed as uuid), :url, :hash, :title, :summary, :pub)
                   on conflict (url_hash) do nothing
                   returning id::text as id""",
                {
                    "outlet": outlet_id,
                    "feed": feed_id,
                    "url": normalize_url(it.url),
                    "hash": url_hash(it.url),
                    "title": it.title[:500],
                    "summary": it.summary,
                    "pub": it.published_at,
                },
            )
            if row:
                new_ids.append(row["id"])
        await execute(
            conn,
            """update feeds set last_polled_at = now(), last_ok_at = now(), consecutive_failures = 0,
               last_error = null, verified = true where id = cast(:id as uuid)""",
            {"id": feed_id},
        )
    for aid in new_ids:
        await _defer(fetch_article, f"fetch:{aid}", article_id=aid)
    log.info("feed_polled", feed_id=feed_id, items=len(items), new=len(new_ids))
    return len(new_ids)


# --------------------------------------------------------------------------- fetch + extract


@app.task(queue="io", name="fetch_article", retry=NETWORK_RETRY)
async def fetch_article(article_id: str) -> str:
    async with transaction() as conn:
        art = await fetch_one(conn, "select url, status::text as status from articles where id = cast(:id as uuid)", {"id": article_id})
    if not art or art["status"] not in ("discovered", "failed"):
        return "skip"
    if is_gnews_url(art["url"]):
        resolved = await _resolve_gnews(article_id, art["url"])
        if resolved is None:
            return "duplicate"
        if resolved == "":
            return "failed"
        art["url"] = resolved
    try:
        res = await fetcher().get(art["url"])
        ex = extract_article(res.text, res.final_url)
    except (BlockedURLError, ExtractionEmpty) as e:
        await _fail(article_id, str(e))
        return "failed"
    except FetchError as e:
        if not e.retryable:
            await _fail(article_id, str(e))
            return "failed"
        raise

    body_sha = hashlib.sha256(ex.text.encode()).hexdigest()
    async with transaction() as conn:
        await execute(
            conn,
            """update articles set
                 status = 'extracted', fetched_at = now(), body = :body, excerpt = :excerpt, lang = :lang,
                 title = coalesce(title, :title), author = :author,
                 published_at = coalesce(published_at, :pub), canonical_url = :canonical,
                 minhash = :minhash, error = null
               where id = cast(:id as uuid)""",
            {
                "id": article_id,
                "body": ex.text,
                "excerpt": excerpt(ex.text),
                "lang": guess_lang(ex.text),
                "title": ex.title,
                "author": ex.author,
                "pub": ex.published_at,
                "canonical": ex.canonical_url,
                "minhash": minhash(ex.text),
            },
        )
        await execute(
            conn,
            "insert into article_versions (article_id, title, body_sha256) values (cast(:id as uuid), :t, :h)",
            {"id": article_id, "t": ex.title, "h": body_sha},
        )
    await _defer(process_article, f"process:{article_id}", article_id=article_id)
    return "extracted"


_gnews: GNewsDecoder | None = None


async def _resolve_gnews(article_id: str, gnews_url: str) -> str | None:
    """Swap a Google News wrapper link for the publisher URL; re-attribute the outlet; dedupe against direct feeds.

    Returns the publisher URL, None when the same article already exists (this row becomes a duplicate),
    or "" when the link can't be decoded (row marked failed).
    """
    global _gnews
    if _gnews is None:
        _gnews = GNewsDecoder()
    try:
        real = await _gnews.decode(gnews_url)
    except GNewsDecodeError as e:
        if e.retryable:
            raise FetchError(str(e), retryable=True) from e
        await _fail(article_id, f"gnews: {e}")
        return ""
    new_hash = url_hash(real)
    async with transaction() as conn:
        existing = await fetch_one(
            conn, "select id::text as id from articles where url_hash = :h and id <> cast(:id as uuid)",
            {"h": new_hash, "id": article_id},
        )
        if existing:
            await execute(
                conn,
                "update articles set status = 'duplicate', duplicate_of = cast(:d as uuid) where id = cast(:id as uuid)",
                {"d": existing["id"], "id": article_id},
            )
            return None
        outlet = await fetch_one(
            conn, "select id::text as id from outlets where :d = domain or :d like '%.' || domain",
            {"d": domain_of(real)},
        )
        await execute(
            conn,
            """update articles set url = :u, url_hash = :h, canonical_url = :u,
                 outlet_id = coalesce(cast(:o as uuid), outlet_id) where id = cast(:id as uuid)""",
            {"u": normalize_url(real), "h": new_hash, "o": outlet["id"] if outlet else None, "id": article_id},
        )
    return real


async def _fail(article_id: str, error: str) -> None:
    async with transaction() as conn:
        await execute(
            conn,
            "update articles set status = 'failed', error = :e where id = cast(:id as uuid)",
            {"id": article_id, "e": error[:500]},
        )


# --------------------------------------------------------------------------- normalise, dedupe, geotag


async def _gazetteer(conn: Any) -> Gazetteer:
    rows = await fetch_all(
        conn,
        "select id::text as id, level::text as level, name_en, name_hi from geo_units where level in ('district', 'ac')",
    )
    return Gazetteer([GeoName(r["id"], r["level"], tuple(n for n in (r["name_en"], r["name_hi"]) if n)) for r in rows])


@app.task(queue="cpu", name="process_article")
async def process_article(article_id: str) -> str:
    async with transaction() as conn:
        art = await fetch_one(
            conn,
            """select id::text as id, outlet_id::text as outlet_id, title, body, minhash, published_at
               from articles where id = cast(:id as uuid)""",
            {"id": article_id},
        )
        if not art or not art["body"]:
            return "skip"
        since = (art["published_at"] or datetime.now(UTC)) - CLUSTER_WINDOW
        prior_rows = await fetch_all(
            conn,
            """select id::text as id, outlet_id::text as outlet_id, minhash from articles
               where id <> cast(:id as uuid) and minhash is not null and duplicate_of is null
                 and coalesce(published_at, discovered_at) >= :since
               order by discovered_at desc limit 2000""",
            {"id": article_id, "since": since},
        )
        priors = [Prior(r["id"], r["outlet_id"], list(r["minhash"])) for r in prior_rows]
        dup = find_duplicate(art["outlet_id"], list(art["minhash"] or []), priors)
        if dup:
            await execute(
                conn,
                "update articles set status = 'duplicate', duplicate_of = cast(:d as uuid) where id = cast(:id as uuid)",
                {"id": article_id, "d": dup[0]},
            )
            # Syndicated copies still count toward the original's story coverage.
            await execute(
                conn,
                """insert into story_members (story_id, article_id, similarity)
                   select sm.story_id, cast(:id as uuid), :sim from story_members sm where sm.article_id = cast(:d as uuid)
                   on conflict do nothing""",
                {"id": article_id, "d": dup[0], "sim": dup[1]},
            )
            return "duplicate"

        gaz = await _gazetteer(conn)
        for geo_id, conf in gaz.match((art["title"] or "") + "\n" + art["body"]):
            await execute(
                conn,
                """insert into article_geo (article_id, geo_unit_id, confidence, method)
                   values (cast(:a as uuid), cast(:g as uuid), :c, 'gazetteer') on conflict do nothing""",
                {"a": article_id, "g": geo_id, "c": conf},
            )
        await execute(conn, "update articles set status = 'normalised' where id = cast(:id as uuid)", {"id": article_id})
    await _defer(triage_article, f"triage:{article_id}", article_id=article_id)
    return "normalised"


# --------------------------------------------------------------------------- triage (local model)


@app.task(queue="local-llm", name="triage_article", retry=LLM_RETRY)
async def triage_article(article_id: str) -> str:
    async with transaction() as conn:
        art = await fetch_one(conn, "select title, body from articles where id = cast(:id as uuid)", {"id": article_id})
    if not art or not art["body"]:
        return "skip"
    result = await router().run(
        TRIAGE,
        stage="triage",
        values={"title": art["title"] or "", "text": art["body"][:4000]},
        schema=TriageResult,
        difficulty=0.1,  # triage is easy: prefer the local model
    )
    tri: TriageResult = result.output
    async with transaction() as conn:
        await execute(
            conn,
            "update articles set is_civic = :c, status = case when :c then status else 'skipped' end where id = cast(:id as uuid)",
            {"id": article_id, "c": tri.is_civic},
        )
    if not tri.is_civic:
        return "not civic"
    await _defer(embed_and_cluster, f"embed:{article_id}", article_id=article_id)
    await _defer(
        analyse_article,
        f"analyse:{article_id}",
        article_id=article_id,
        contentious=tri.contentious,
        parties_hint=len(tri.parties_mentioned),
    )
    await _defer(summarise_article, f"summarise:{article_id}", article_id=article_id)
    return "civic"


# --------------------------------------------------------------------------- embed + cluster into stories


@app.task(queue="local-llm", name="embed_and_cluster", retry=LLM_RETRY)
async def embed_and_cluster(article_id: str) -> str:
    async with transaction() as conn:
        art = await fetch_one(
            conn,
            "select title, excerpt, body, outlet_id::text as outlet_id, published_at from articles where id = cast(:id as uuid)",
            {"id": article_id},
        )
    if not art:
        return "skip"
    text = f"{art['title'] or ''}\n{(art['body'] or art['excerpt'] or '')[:2000]}"
    vectors, _model = await router().embed([text])
    vec = vector_literal(vectors[0])
    since = (art["published_at"] or datetime.now(UTC)) - CLUSTER_WINDOW
    async with transaction() as conn:
        await execute(
            conn, "update articles set embedding = cast(:v as halfvec) where id = cast(:id as uuid)", {"id": article_id, "v": vec}
        )
        near = await fetch_one(
            conn,
            """select id::text as id, centroid <=> cast(:v as halfvec) as dist from stories
               where last_seen_at >= :since and centroid is not null
               order by centroid <=> cast(:v as halfvec) limit 1""",
            {"v": vec, "since": since},
        )
        if near and near["dist"] <= CLUSTER_MAX_DISTANCE:
            story_id = near["id"]
            await execute(
                conn,
                """insert into story_members (story_id, article_id, similarity)
                   values (cast(:s as uuid), cast(:a as uuid), :sim) on conflict do nothing""",
                {"s": story_id, "a": article_id, "sim": 1 - near["dist"]},
            )
        else:
            row = await fetch_one(
                conn,
                """insert into stories (title, centroid, state_codes) values (:t, cast(:v as halfvec), '{UP}')
                   returning id::text as id""",
                {"t": art["title"] or "(untitled)", "v": vec},
            )
            assert row is not None
            story_id = row["id"]
            await execute(
                conn,
                "insert into story_members (story_id, article_id, similarity) values (cast(:s as uuid), cast(:a as uuid), 1)",
                {"s": story_id, "a": article_id},
            )
        # Refresh coverage count + recency. (Centroid stays = first article; cheap and stable for a POC.)
        await execute(
            conn,
            """update stories s set last_seen_at = now(),
                 outlet_count = (select count(distinct a.outlet_id) from story_members m
                                 join articles a on a.id = m.article_id where m.story_id = s.id)
               where s.id = cast(:s as uuid)""",
            {"s": story_id},
        )
    return story_id


# --------------------------------------------------------------------------- analyse (smart-routed cloud)


async def _party_matcher(conn: Any) -> PartyMatcher:
    rows = await fetch_all(conn, "select id::text as id, slug, name_en, name_hi, abbreviation, aliases from parties")
    return PartyMatcher(
        [
            PartyName(
                r["id"],
                r["slug"],
                tuple(n for n in (r["name_en"], r["name_hi"], r["abbreviation"], *(r["aliases"] or [])) if n),
            )
            for r in rows
        ]
    )


@app.task(queue="cloud-llm", name="analyse_article", retry=LLM_RETRY)
async def analyse_article(
    article_id: str,
    contentious: bool = False,
    parties_hint: int = 0,
    force_model: str | None = None,
    force_node: str | None = None,
) -> str:
    async with transaction() as conn:
        art = await fetch_one(
            conn,
            """select a.title, a.body, a.lang, a.published_at, o.name as outlet,
                      (select s.outlet_count from story_members m join stories s on s.id = m.story_id
                       where m.article_id = a.id limit 1) as outlet_count
               from articles a left join outlets o on o.id = a.outlet_id where a.id = cast(:id as uuid)""",
            {"id": article_id},
        )
        matcher = await _party_matcher(conn)
    if not art or not art["body"]:
        return "skip"
    body = art["body"][:BODY_CHARS_FOR_LLM]
    difficulty = estimate_difficulty(
        text_len=len(body),
        lang=art["lang"] or "en",
        parties_mentioned=max(parties_hint, len(matcher.mentioned_in(body))),
        outlet_count=art["outlet_count"] or 1,
        contentious=contentious,
    )
    values = {
        "outlet": art["outlet"] or "unknown",
        "published": str(art["published_at"] or ""),
        "title": art["title"] or "",
        "text": body,
    }
    r = router()
    result = await r.run(
        ANALYSE, stage="analyse", values=values, schema=ArticleAnalysis,
        difficulty=difficulty, force_model=force_model, force_node=force_node,
    )
    analysis: ArticleAnalysis = result.output
    if analysis.confidence < ESCALATE_BELOW_CONFIDENCE and not force_model:
        try:
            result = await r.escalate(
                ANALYSE, stage="analyse", values=values, schema=ArticleAnalysis, already_used={result.model}
            )
            analysis = result.output
        except NoRouteError:
            log.info("escalation_unavailable", article_id=article_id)

    await _save_analysis(article_id, body, analysis, result, matcher, difficulty)
    await _queue_auto_factchecks(article_id, outlet_count=art["outlet_count"] or 1)
    return result.model


async def _queue_auto_factchecks(article_id: str, *, outlet_count: int) -> None:
    """Fact-check the most check-worthy claims automatically, within the daily cap (free-tier budget).

    Legal and statistical claims always qualify (cheap to verify against our own data); events/quotes only when
    the story is widely covered (3+ outlets).
    """
    s = get_settings()
    async with transaction() as conn:
        done_today = await fetch_one(
            conn,
            """select count(*)::int as n from claims
               where factcheck_status in ('queued', 'running')
                  or (factcheck_status <> 'none' and factchecked_at >= date_trunc('day', now()))""",
        )
        budget = s.factcheck_daily_cap - (done_today["n"] if done_today else 0)
        if budget <= 0:
            return
        rows = await fetch_all(
            conn,
            """select id::text as id, type::text as type from claims
               where article_id = cast(:a as uuid) and status = 'draft' and factcheck_status = 'none'
                 and checkworthiness >= :min
               order by checkworthiness desc limit 2""",
            {"a": article_id, "min": s.factcheck_min_checkworthiness},
        )
        chosen = [r for r in rows if r["type"] in ("statistic", "legal") or outlet_count >= 3][:budget]
        for r in chosen:
            await execute(conn, "update claims set factcheck_status = 'queued' where id = cast(:id as uuid)", {"id": r["id"]})
    for r in chosen:
        await _defer(factcheck_claim, f"factcheck:{r['id']}", claim_id=r["id"])


async def _save_analysis(
    article_id: str, body: str, analysis: ArticleAnalysis, result: Any, matcher: PartyMatcher, difficulty: float
) -> None:
    raw = analysis.model_dump()
    raw["_routing"] = {"reason": result.routing_reason, "escalated": result.escalated, "difficulty": difficulty}
    async with transaction() as conn:
        row = await fetch_one(
            conn,
            """insert into analyses (article_id, stage, model, node_id, prompt_version, entities, confidence, raw)
               values (cast(:a as uuid), 'analyse', :model, :node, :pv, cast(:ent as jsonb), :conf, cast(:raw as jsonb))
               on conflict (article_id, stage, prompt_version, model) do update
                 set raw = excluded.raw, confidence = excluded.confidence, status = 'draft', created_at = now()
               returning id::text as id""",
            {
                "a": article_id,
                "model": result.model,
                "node": result.node_id,
                "pv": ANALYSE.ref,
                "ent": json.dumps([e.model_dump() for e in analysis.entities], ensure_ascii=False),
                "conf": analysis.confidence,
                "raw": json.dumps(raw, ensure_ascii=False),
            },
        )
        assert row is not None
        aid = row["id"]
        for tbl in ("stances", "propaganda_spans"):
            await execute(conn, f"delete from {tbl} where analysis_id = cast(:id as uuid)", {"id": aid})  # noqa: S608
        await execute(conn, "delete from claims where analysis_id = cast(:id as uuid) and status = 'draft'", {"id": aid})

        for st in analysis.stances:
            party = matcher.resolve(st.party)
            if not party:
                continue  # unknown party names are kept in `raw` for the admin to map
            evidence = [
                {"quote": q, "start": loc[0], "end": loc[1]}
                for q in st.evidence_quotes
                if (loc := locate_quote(body, q))
            ]
            await execute(
                conn,
                """insert into stances (analysis_id, party_id, score, reasoning, evidence)
                   values (cast(:a as uuid), cast(:p as uuid), :s, :r, cast(:e as jsonb))
                   on conflict (analysis_id, party_id) do nothing""",
                {"a": aid, "p": party.party_id, "s": st.score, "r": st.reasoning, "e": json.dumps(evidence, ensure_ascii=False)},
            )
        for sp in analysis.propaganda:
            loc = locate_quote(body, sp.quote)
            if not loc:
                continue  # quote not in the article → hallucinated span, drop it
            await execute(
                conn,
                """insert into propaganda_spans (analysis_id, technique, start_char, end_char, quote, explanation)
                   values (cast(:a as uuid), :t, :s, :e, :q, :x)""",
                {"a": aid, "t": sp.technique, "s": loc[0], "e": loc[1], "q": body[loc[0] : loc[1]], "x": sp.explanation},
            )
        for c in analysis.claims:
            await execute(
                conn,
                """insert into claims (analysis_id, article_id, text, type, checkworthiness, model)
                   values (cast(:a as uuid), cast(:art as uuid), :t, cast(:ty as claim_type), :cw, :m)""",
                {"a": aid, "art": article_id, "t": c.text, "ty": c.type, "cw": c.checkworthiness, "m": result.model},
            )
        await execute(conn, "update articles set status = 'analysed' where id = cast(:id as uuid)", {"id": article_id})


# --------------------------------------------------------------------------- summarise (Ollama Cloud first)


@app.task(queue="ollama-cloud", name="summarise_article", retry=LLM_RETRY)
async def summarise_article(article_id: str) -> str:
    async with transaction() as conn:
        art = await fetch_one(conn, "select title, body from articles where id = cast(:id as uuid)", {"id": article_id})
    if not art or not art["body"]:
        return "skip"
    result = await router().run(
        SUMMARISE,
        stage="summarise",
        values={"title": art["title"] or "", "text": art["body"][:BODY_CHARS_FOR_LLM]},
        schema=SummaryOut,
        difficulty=0.2,
    )
    out: SummaryOut = result.output
    async with transaction() as conn:
        await execute(
            conn,
            """insert into analyses (article_id, stage, model, node_id, prompt_version, summary, raw)
               values (cast(:a as uuid), 'summarise', :m, :n, :pv, :s, cast(:raw as jsonb))
               on conflict (article_id, stage, prompt_version, model) do update set summary = excluded.summary""",
            {
                "a": article_id,
                "m": result.model,
                "n": result.node_id,
                "pv": SUMMARISE.ref,
                "s": out.summary,
                "raw": json.dumps(out.model_dump(), ensure_ascii=False),
            },
        )
    return result.model


# --------------------------------------------------------------------------- fact-check agent (LangGraph)

_http: httpx.AsyncClient | None = None


def http() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(timeout=30)
    return _http


@app.task(queue="cloud-llm", name="factcheck_claim", retry=LLM_RETRY)
async def factcheck_claim(claim_id: str) -> str:
    """Run the fact-check agent until it pauses for editor review (suggested verdict + numbered evidence)."""
    from nazariya_core.factcheck.graph import start_factcheck

    return await start_factcheck(claim_id, router(), http())


@app.task(queue="cloud-llm", name="resume_factcheck")
async def resume_factcheck(claim_id: str, decision: dict[str, Any]) -> str:
    """Resume a paused fact-check with the editor's decision (approve / override verdict)."""
    from nazariya_core.factcheck.graph import resume_factcheck as _resume

    await _resume(claim_id, decision, router(), http())
    return "done"


# --------------------------------------------------------------------------- web push


@app.task(queue="io", name="notify_story_published")
async def notify_story_published(story_id: str) -> dict[str, int]:
    """Push "new verified story in your area" to subscribers of the story's constituencies/districts.

    At most one alert per subscriber per `push_min_hours_between` hours, and never twice for the same story.
    """
    from nazariya_core import push

    s = get_settings()
    if not s.vapid_private_key:
        return {"skipped": 1}
    async with transaction() as conn:
        story = await fetch_one(
            conn,
            """select id::text as id, coalesce(neutral_title, title) as title, outlet_count from stories
               where id = cast(:id as uuid) and status = 'published'""",
            {"id": story_id},
        )
        if not story:
            return {"skipped": 1}
        units = await fetch_all(
            conn,
            """select distinct g.level::text as level, g.code, p.code as parent_code, p.level::text as parent_level
               from story_members sm join article_geo ag on ag.article_id = sm.article_id
               join geo_units g on g.id = ag.geo_unit_id left join geo_units p on p.id = g.parent_id
               where sm.story_id = cast(:id as uuid) and ag.confidence >= 0.6""",
            {"id": story_id},
        )
        topics = sorted({f"{u['level']}:{u['code']}" for u in units if u["level"] in ("ac", "district")}
                        | {f"district:{u['parent_code']}" for u in units if u["parent_level"] == "district"})
        if not topics:
            return {"no_topics": 1}
        subs = await fetch_all(
            conn,
            """select s.id::text as id, s.endpoint, s.p256dh, s.auth, s.lang from push_subscriptions s
               where s.topics && cast(:t as text[])
                 and (s.last_sent_at is null or s.last_sent_at < now() - make_interval(hours => :h))
                 and not exists (select 1 from push_deliveries d where d.subscription_id = s.id
                                 and d.story_id = cast(:story as uuid))
               limit 5000""",
            {"t": topics, "h": int(s.push_min_hours_between), "story": story_id},
        )
    sent = failed = removed = 0
    for sub in subs:
        body_en = f"{story['outlet_count']} outlets covered this — see how each framed it."
        body_hi = f"{story['outlet_count']} संस्थानों ने यह ख़बर दी — देखें किसने कैसे दिखाई।"
        result = await push.send(
            sub,
            {"title": story["title"], "body": body_hi if sub["lang"] == "hi" else body_en,
             "url": f"/story/{story_id}", "tag": f"story-{story_id}"},
        )
        async with transaction() as conn:
            if result.gone:
                await execute(conn, "delete from push_subscriptions where id = cast(:id as uuid)", {"id": sub["id"]})
                removed += 1
                continue
            await execute(
                conn,
                """insert into push_deliveries (subscription_id, story_id, ok, status)
                   values (cast(:s as uuid), cast(:st as uuid), :ok, :code) on conflict do nothing""",
                {"s": sub["id"], "st": story_id, "ok": result.ok, "code": result.status},
            )
            await execute(
                conn,
                """update push_subscriptions set last_sent_at = case when :ok then now() else last_sent_at end,
                     failures = case when :ok then 0 else failures + 1 end where id = cast(:id as uuid)""",
                {"ok": result.ok, "id": sub["id"]},
            )
        sent += int(result.ok)
        failed += int(not result.ok)
    log.info("push_fanout", story_id=story_id, topics=topics, sent=sent, failed=failed, removed=removed)
    return {"sent": sent, "failed": failed, "removed": removed}


# --------------------------------------------------------------------------- stats loaders


@app.periodic(cron="0 3 2 * *")  # 02:00 UTC on the 2nd of every month
@app.task(queue="io", name="refresh_stats")
async def refresh_stats(timestamp: int) -> dict[str, str]:
    """Re-run every loader that has a configured source. Failures are recorded per loader, not fatal."""
    from .loaders.common import datagov_records, read_source
    from .loaders.jjm import load_jjm
    from .loaders.mospi import load_mospi
    from .loaders.ncrb import load_ncrb
    from .loaders.pmgsy import load_pmgsy

    s = get_settings()
    report: dict[str, str] = {}

    async def attempt(name: str, coro: Any) -> None:
        try:
            await coro
            report[name] = "ok"
        except Exception as e:  # noqa: BLE001 — each loader is independent
            report[name] = f"failed: {e}"
            log.warning("loader_failed", loader=name, error=str(e))

    async def ncrb(resource_id: str, kind: str) -> None:
        rows = await datagov_records(resource_id, s.data_gov_in_api_key)
        await load_ncrb(rows, kind=kind, source=f"data.gov.in:{resource_id}")

    async def from_url(url: str, loader: Any, with_features: bool = False) -> None:
        rows, feats = await read_source(url)
        await (loader(rows, feats, source=url) if with_features else loader(rows, source=url))

    if s.ncrb_ipc_resource_id:
        await attempt("ncrb_ipc", ncrb(s.ncrb_ipc_resource_id, "ipc"))
    if s.ncrb_women_resource_id:
        await attempt("ncrb_women", ncrb(s.ncrb_women_resource_id, "women"))
    if s.jjm_source_url:
        await attempt("jjm", from_url(s.jjm_source_url, load_jjm))
    if s.pmgsy_source_url:
        await attempt("pmgsy", from_url(s.pmgsy_source_url, load_pmgsy, with_features=True))
    await attempt("mospi_plfs", load_mospi())
    return report


# --------------------------------------------------------------------------- ops


@app.periodic(cron="* * * * *")
@app.task(queue="cpu", name="llm_heartbeat")
async def llm_heartbeat(timestamp: int) -> dict[str, str]:
    report = await router().heartbeat()
    log.info("llm_heartbeat", **report)
    return report


@app.task(queue="cloud-llm", name="rerun_analysis")
async def rerun_analysis(article_id: str, model: str | None = None, node: str | None = None) -> str:
    """Admin "Re-run with…": new draft analysis from the chosen model, shown side by side with the old one."""
    return await analyse_article(article_id=article_id, force_model=model, force_node=node)
