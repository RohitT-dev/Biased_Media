"""Evidence gathering for the fact-check agent. Every item carries a source URL so verdicts are traceable."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from ..db import execute, fetch_all, vector_literal
from ..logging import get_logger
from ..matching import Gazetteer, GeoName
from ..schemas import StatPlan
from ..settings import get_settings
from .logic import Evidence, keywords, legal_refs, token_overlap

log = get_logger(__name__)

FACTCHECK_API = "https://factchecktools.googleapis.com/v1alpha1/claims:search"


async def google_factchecks(http: httpx.AsyncClient, conn: AsyncConnection, claim: str, lang: str) -> list[Evidence]:
    """Existing fact-checks (ClaimReview) from IFCN signatories via Google Fact Check Tools. Also cached locally."""
    key = get_settings().google_factcheck_api_key
    if not key:
        return []
    out: list[Evidence] = []
    query = " ".join(keywords(claim, 10))
    for language in dict.fromkeys([lang if lang in ("en", "hi") else "en", "en"]):
        try:
            resp = await http.get(
                FACTCHECK_API,
                params={"query": query, "languageCode": language, "pageSize": 10, "key": key},
                timeout=20,
            )
            resp.raise_for_status()
        except httpx.HTTPError as e:
            log.warning("factcheck_api_failed", error=str(e))
            continue
        for c in resp.json().get("claims", []):
            for review in c.get("claimReview", [])[:2]:
                url = review.get("url")
                if not url:
                    continue
                publisher = (review.get("publisher") or {}).get("name") or (review.get("publisher") or {}).get("site")
                ev = Evidence(
                    kind="factcheck",
                    title=f"{publisher or 'Fact-checker'}: {review.get('title') or c.get('text', '')[:120]}",
                    snippet=f"Claim reviewed: {c.get('text', '')}"
                    + (f" (claimant: {c['claimant']})" if c.get("claimant") else ""),
                    source_url=url,
                    rating=review.get("textualRating"),
                    relevance=token_overlap(claim, c.get("text", "")),
                )
                out.append(ev)
                await execute(
                    conn,
                    """insert into factcheck_refs (claim_text, publisher, url, rating, lang, reviewed_at, claimant, title)
                       values (:t, :p, :u, :r, :l, :d, :c, :ti)
                       on conflict (url) do update set rating = excluded.rating""",
                    {
                        "t": c.get("text", ""),
                        "p": publisher,
                        "u": url,
                        "r": review.get("textualRating"),
                        "l": review.get("languageCode"),
                        "d": _parse_dt(review.get("reviewDate")),
                        "c": c.get("claimant"),
                        "ti": review.get("title"),
                    },
                )
    return out


async def local_factchecks(conn: AsyncConnection, embedding: list[float] | None, claim: str) -> list[Evidence]:
    """Previously seen fact-checks similar to this claim (vector search when embedded, else trigram-ish keyword)."""
    if embedding:
        rows = await fetch_all(
            conn,
            """select claim_text, publisher, url, rating, title, 1 - (embedding <=> cast(:v as halfvec)) as sim
               from factcheck_refs where embedding is not null
               order by embedding <=> cast(:v as halfvec) limit 5""",
            {"v": vector_literal(embedding)},
        )
    else:
        kw = keywords(claim, 5)
        if not kw:
            return []
        rows = await fetch_all(
            conn,
            """select claim_text, publisher, url, rating, title, 0.0 as sim from factcheck_refs
               where claim_text ilike any(:pats) limit 5""",
            {"pats": [f"%{k}%" for k in kw]},
        )
    return [
        Evidence(
            kind="factcheck",
            title=f"{r['publisher'] or 'Fact-checker'}: {r['title'] or r['claim_text'][:120]}",
            snippet=f"Claim reviewed: {r['claim_text']}",
            source_url=r["url"],
            rating=r["rating"],
            relevance=max(float(r["sim"] or 0), token_overlap(claim, r["claim_text"])),
        )
        for r in rows
        if (r["sim"] or 0) >= 0.75 or token_overlap(claim, r["claim_text"]) >= 0.5
    ]


async def stats_evidence(conn: AsyncConnection, plan: StatPlan) -> list[Evidence]:
    """Look the statistic up in our own tables (loaded from NCRB, JJM, PMGSY, MoSPI...)."""
    terms = [t for t in plan.metric_terms if len(t) > 2][:6]
    if not terms:
        return []
    metrics = await fetch_all(
        conn,
        """select id::text as id, key, name_en, unit, source, source_url from metrics
           where name_en ilike any(:pats) or key ilike any(:pats) limit 5""",
        {"pats": [f"%{t}%" for t in terms]},
    )
    if not metrics:
        return []
    units = await fetch_all(
        conn,
        "select id::text as id, level::text as level, name_en, name_hi, state_code from geo_units where level in ('state','district')",
    )
    gaz = Gazetteer([GeoName(u["id"], u["level"], tuple(n for n in (u["name_en"], u["name_hi"]) if n)) for u in units])
    place_ids = [gid for p in plan.places for gid, _ in gaz.match(p)] or [u["id"] for u in units if u["level"] == "state"]
    out: list[Evidence] = []
    for m in metrics:
        rows = await fetch_all(
            conn,
            """select g.name_en, g.level::text as level, mv.period, mv.value::float as value, mv.source_url
               from metric_values mv join geo_units g on g.id = mv.geo_unit_id
               where mv.metric_id = cast(:m as uuid) and mv.geo_unit_id = any(cast(:g as uuid[]))
                 and (cast(:p as text) is null or mv.period like :p || '%')
               order by mv.period desc limit 6""",
            {"m": m["id"], "g": place_ids, "p": plan.period},
        )
        bench = await fetch_all(
            conn,
            """select period, value::float as value from metric_benchmarks where metric_id = cast(:m as uuid)
               order by period desc limit 2""",
            {"m": m["id"]},
        )
        for r in rows:
            nat = next((b for b in bench if b["period"] == r["period"]), None)
            out.append(
                Evidence(
                    kind="stat",
                    title=f"{m['name_en']} — {r['name_en']} ({r['period']})",
                    snippet=f"{m['name_en']} in {r['name_en']}, {r['period']}: {r['value']:g} {m['unit'] or ''}".strip()
                    + (f". National: {nat['value']:g}." if nat else ".")
                    + f" Source: {m['source']} (government-reported).",
                    source_url=r["source_url"] or m["source_url"],
                    relevance=0.8,
                )
            )
    return out


async def legal_evidence(conn: AsyncConnection, claim: str, embedding: list[float] | None) -> list[Evidence]:
    """Exact Article/Section references first, then semantic search over the Constitution + Acts."""
    out: list[Evidence] = []
    refs = legal_refs(claim)
    if refs:
        rows = await fetch_all(
            conn,
            """select c.ref, c.text, d.title, d.source_url from legal_chunks c join legal_docs d on d.id = c.doc_id
               where c.ref = any(:refs) or c.ref like any(:prefixes) limit 6""",
            {"refs": refs, "prefixes": [r + " (part%" for r in refs]},
        )
        out += [
            Evidence(kind="legal", title=f"{r['title']}, {r['ref']}", snippet=r["text"], source_url=r["source_url"], relevance=0.95)
            for r in rows
        ]
    if embedding:
        rows = await fetch_all(
            conn,
            """select c.ref, c.text, d.title, d.source_url, 1 - (c.embedding <=> cast(:v as halfvec)) as sim
               from legal_chunks c join legal_docs d on d.id = c.doc_id where c.embedding is not null
               order by c.embedding <=> cast(:v as halfvec) limit 5""",
            {"v": vector_literal(embedding)},
        )
        out += [
            Evidence(kind="legal", title=f"{r['title']}, {r['ref']}", snippet=r["text"], source_url=r["source_url"], relevance=float(r["sim"]))
            for r in rows
            if float(r["sim"]) >= 0.45
        ]
    return out


async def corpus_evidence(
    conn: AsyncConnection,
    claim: str,
    embedding: list[float] | None,
    article_id: str,
    published_at: datetime | None,
) -> list[Evidence]:
    """How other outlets and government releases (PIB) reported the same thing, within ±7 days."""
    centre = published_at or datetime.now().astimezone()
    params: dict[str, Any] = {"a": article_id, "lo": centre - timedelta(days=7), "hi": centre + timedelta(days=7)}
    if embedding:
        params["v"] = vector_literal(embedding)
        rows = await fetch_all(
            conn,
            """select a.title, a.excerpt, a.body, a.url, o.name as outlet, 1 - (a.embedding <=> cast(:v as halfvec)) as sim
               from articles a left join outlets o on o.id = a.outlet_id
               where a.id <> cast(:a as uuid) and a.embedding is not null and a.duplicate_of is null
                 and coalesce(a.published_at, a.discovered_at) between :lo and :hi
               order by a.embedding <=> cast(:v as halfvec) limit 6""",
            params,
        )
    else:
        params["q"] = " | ".join(keywords(claim, 6)) or "news"
        rows = await fetch_all(
            conn,
            """select a.title, a.excerpt, a.body, a.url, o.name as outlet, 0.5 as sim
               from articles a left join outlets o on o.id = a.outlet_id
               where a.id <> cast(:a as uuid) and a.duplicate_of is null
                 and coalesce(a.published_at, a.discovered_at) between :lo and :hi
                 and to_tsvector('simple', coalesce(a.title,'') || ' ' || coalesce(a.body,'')) @@ to_tsquery('simple', :q)
               limit 6""",
            params,
        )
    out: list[Evidence] = []
    kw = keywords(claim, 8)
    for r in rows:
        if float(r["sim"]) < 0.55:
            continue
        body = r["body"] or r["excerpt"] or ""
        out.append(
            Evidence(
                kind="web",
                title=f"{r['outlet'] or 'Outlet'}: {r['title']}",
                snippet=_best_passage(body, kw),
                source_url=r["url"],
                relevance=float(r["sim"]),
            )
        )
    return out


def _best_passage(text: str, kw: list[str], width: int = 600) -> str:
    """The window of the article that mentions the most claim keywords."""
    if len(text) <= width:
        return text
    low = text.lower()
    best, best_score = 0, -1
    for start in range(0, max(1, len(text) - width), width // 3):
        window = low[start : start + width]
        score = sum(window.count(k) for k in kw)
        if score > best_score:
            best, best_score = start, score
    return ("…" if best else "") + text[best : best + width] + "…"


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
