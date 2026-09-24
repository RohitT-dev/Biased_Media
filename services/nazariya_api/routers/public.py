"""Public, read-only, CDN-cached endpoints. Only APPROVED analyses and PUBLISHED stories ever leave here."""

from __future__ import annotations

import base64
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncConnection

from nazariya_core.db import execute, fetch_all, fetch_one, transaction
from nazariya_core.push import endpoint_allowed, valid_topics
from nazariya_core.settings import get_settings

from ..deps import cache, db
from ..errors import ApiError
from ..schemas import (
    ArticleCoverage,
    Choropleth,
    ClaimOut,
    GeoUnit,
    LocateResult,
    MetricMeta,
    Outlet,
    PushSubscribe,
    PushUnsubscribe,
    Representative,
    Scorecard,
    ScorecardMetric,
    StanceOut,
    StoryDetail,
    StoryList,
)

router = APIRouter(prefix="/v1/public", tags=["public"])

_GEO_COLS = "id::text as id, level::text as level, code, state_code, name_en, name_hi, slug, ac_no"


# ------------------------------------------------------------------ geo


@router.get("/geo/{state_code}/units", response_model=list[GeoUnit], dependencies=[Depends(cache(86400))])
async def list_units(
    state_code: str, level: str = Query("district", pattern="^(district|ac|pc)$"), conn: AsyncConnection = Depends(db)
) -> list[dict[str, Any]]:
    return await fetch_all(
        conn,
        f"select {_GEO_COLS} from geo_units where state_code = :s and level = cast(:l as geo_level) order by name_en",  # noqa: S608
        {"s": state_code.upper(), "l": level},
    )


@router.get("/geo/units/{unit_id}", response_model=GeoUnit, dependencies=[Depends(cache(86400))])
async def get_unit(unit_id: str, conn: AsyncConnection = Depends(db)) -> dict[str, Any]:
    row = await fetch_one(conn, f"select {_GEO_COLS} from geo_units where id = cast(:id as uuid)", {"id": unit_id})  # noqa: S608
    if not row:
        raise ApiError(404, "not_found", "geo unit not found")
    return row


@router.get("/geo/locate", response_model=LocateResult)
async def locate(
    lat: float = Query(ge=6, le=38), lng: float = Query(ge=68, le=98), conn: AsyncConnection = Depends(db)
) -> dict[str, Any]:
    """Point → state/district/AC/PC. Coordinates are not logged or stored."""
    rows = await fetch_all(
        conn,
        f"""select {_GEO_COLS} from geo_units
            where geom is not null and ST_Contains(geom, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326))""",  # noqa: S608
        {"lat": lat, "lng": lng},
    )
    out: dict[str, Any] = {}
    for r in rows:
        out[r["level"]] = r
    if "state" not in out and rows:
        out["state"] = await fetch_one(
            conn, f"select {_GEO_COLS} from geo_units where level = 'state' and state_code = :s", {"s": rows[0]["state_code"]}  # noqa: S608
        )
    return out


# ------------------------------------------------------------------ map


def quantile_breaks(values: list[float], classes: int = 5) -> list[float]:
    if not values:
        return []
    v = sorted(values)
    return [v[min(len(v) - 1, int(len(v) * i / classes))] for i in range(1, classes)]


@router.get("/map/choropleth", response_model=Choropleth, dependencies=[Depends(cache(3600))])
async def choropleth(
    metric: str,
    level: str = Query("district", pattern="^(district|ac)$"),
    state: str = "UP",
    period: str | None = None,
    conn: AsyncConnection = Depends(db),
) -> dict[str, Any]:
    meta = await fetch_one(
        conn,
        "select id::text as id, key, name_en, name_hi, unit, higher_is_better, source, source_url, govt_reported from metrics where key = :k",
        {"k": metric},
    )
    if not meta:
        raise ApiError(404, "unknown_metric", metric)
    if period is None:
        latest = await fetch_one(
            conn,
            """select max(mv.period) as p from metric_values mv join geo_units g on g.id = mv.geo_unit_id
               where mv.metric_id = cast(:m as uuid) and g.level = cast(:l as geo_level) and g.state_code = :s""",
            {"m": meta["id"], "l": level, "s": state.upper()},
        )
        period = latest["p"] if latest else None
    rows = await fetch_all(
        conn,
        """select g.code, mv.value::float as value from metric_values mv join geo_units g on g.id = mv.geo_unit_id
           where mv.metric_id = cast(:m as uuid) and mv.period = :p and g.level = cast(:l as geo_level) and g.state_code = :s""",
        {"m": meta["id"], "p": period, "l": level, "s": state.upper()},
    )
    state_avg = await fetch_one(
        conn,
        """select mv.value::float as value from metric_values mv join geo_units g on g.id = mv.geo_unit_id
           where mv.metric_id = cast(:m as uuid) and mv.period = :p and g.level = 'state' and g.state_code = :s""",
        {"m": meta["id"], "p": period, "s": state.upper()},
    )
    values = {r["code"]: r["value"] for r in rows}
    return {
        "metric": meta,
        "level": level,
        "period": period,
        "values": values,
        "breaks": quantile_breaks(list(values.values())),
        "state_average": state_avg["value"] if state_avg else None,
    }


# ------------------------------------------------------------------ scorecard


def compare(value: float, avg: float | None, higher_is_better: bool | None) -> str:
    if avg is None or higher_is_better is None or avg == 0:
        return "n/a"
    rel = (value - avg) / abs(avg)
    if abs(rel) < 0.05:
        return "similar"
    better = rel > 0 if higher_is_better else rel < 0
    return "better" if better else "worse"


async def _stories_for_unit(conn: AsyncConnection, unit_id: str, limit: int = 10) -> list[dict[str, Any]]:
    return await fetch_all(
        conn,
        """select distinct s.id::text as id, coalesce(s.neutral_title, s.title) as title, s.summary, s.outlet_count,
                  s.first_seen_at, s.last_seen_at
           from stories s
           join story_members sm on sm.story_id = s.id
           join article_geo ag on ag.article_id = sm.article_id
           join geo_units g on g.id = ag.geo_unit_id
           where s.status = 'published' and (g.id = cast(:u as uuid) or g.parent_id = cast(:u as uuid))
           order by s.last_seen_at desc limit :lim""",
        {"u": unit_id, "lim": limit},
    )


@router.get("/geo/units/{unit_id}/scorecard", response_model=Scorecard, dependencies=[Depends(cache(3600))])
async def scorecard(unit_id: str, conn: AsyncConnection = Depends(db)) -> dict[str, Any]:
    unit = await fetch_one(conn, f"select {_GEO_COLS} from geo_units where id = cast(:id as uuid)", {"id": unit_id})  # noqa: S608
    if not unit:
        raise ApiError(404, "not_found", "geo unit not found")
    rows = await fetch_all(
        conn,
        """with latest as (
             select distinct on (mv.metric_id) mv.metric_id, mv.period, mv.value::float as value
             from metric_values mv where mv.geo_unit_id = cast(:u as uuid)
             order by mv.metric_id, mv.period desc)
           select m.key, m.name_en, m.name_hi, m.unit, m.higher_is_better, m.source, m.source_url, m.govt_reported,
                  l.period, l.value,
                  (select sv.value::float from metric_values sv join geo_units sg on sg.id = sv.geo_unit_id
                   where sv.metric_id = l.metric_id and sv.period = l.period and sg.level = 'state'
                     and sg.state_code = :s) as state_average,
                  (select b.value::float from metric_benchmarks b
                   where b.metric_id = l.metric_id and b.scope = 'national' and b.period = l.period) as national_average
           from latest l join metrics m on m.id = l.metric_id order by m.key""",
        {"u": unit_id, "s": unit["state_code"]},
    )
    metrics = [
        ScorecardMetric(
            metric=MetricMeta(**{k: r[k] for k in MetricMeta.model_fields}),
            period=r["period"],
            value=r["value"],
            state_average=r["state_average"],
            national_average=r["national_average"],
            comparison=compare(r["value"], r["state_average"], r["higher_is_better"]),  # type: ignore[arg-type]
        )
        for r in rows
    ]
    reps = await fetch_all(
        conn,
        """select p.name_en, p.name_hi, t.house, pa.name_en as party, pa.abbreviation as party_abbreviation,
                  af.criminal_cases, af.assets_inr, af.source_url as affidavit_url
           from terms t join politicians p on p.id = t.politician_id
           left join parties pa on pa.id = t.party_id
           left join lateral (select * from affidavits a where a.politician_id = p.id
                              order by a.election_year desc limit 1) af on true
           where t.geo_unit_id = cast(:u as uuid) and t.ended_on is null""",
        {"u": unit_id},
    )
    return {
        "unit": unit,
        "metrics": metrics,
        "representatives": [Representative(**r) for r in reps],
        "stories": await _stories_for_unit(conn, unit_id),
    }


# ------------------------------------------------------------------ stories


def _encode_cursor(ts: datetime, sid: str) -> str:
    return base64.urlsafe_b64encode(f"{ts.isoformat()}|{sid}".encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        ts, sid = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        return datetime.fromisoformat(ts), sid
    except Exception as e:  # noqa: BLE001
        raise ApiError(400, "bad_cursor", "invalid cursor") from e


@router.get("/stories", response_model=StoryList, dependencies=[Depends(cache(300))])
async def list_stories(
    state: str = "UP", cursor: str | None = None, limit: int = Query(20, ge=1, le=50), conn: AsyncConnection = Depends(db)
) -> dict[str, Any]:
    params: dict[str, Any] = {"s": state.upper(), "lim": limit + 1}
    where = "status = 'published' and :s = any(state_codes)"
    if cursor:
        ts, sid = _decode_cursor(cursor)
        where += " and (last_seen_at, id) < (:ts, cast(:sid as uuid))"
        params |= {"ts": ts, "sid": sid}
    rows = await fetch_all(
        conn,
        f"""select id::text as id, coalesce(neutral_title, title) as title, summary, outlet_count, first_seen_at, last_seen_at
            from stories where {where} order by last_seen_at desc, id desc limit :lim""",  # noqa: S608
        params,
    )
    next_cursor = _encode_cursor(rows[limit - 1]["last_seen_at"], rows[limit - 1]["id"]) if len(rows) > limit else None
    return {"items": rows[:limit], "next_cursor": next_cursor}


@router.get("/stories/{story_id}", response_model=StoryDetail, dependencies=[Depends(cache(600))])
async def story_detail(story_id: str, conn: AsyncConnection = Depends(db)) -> dict[str, Any]:
    story = await fetch_one(
        conn,
        """select id::text as id, coalesce(neutral_title, title) as title, summary, outlet_count, first_seen_at, last_seen_at
           from stories where id = cast(:id as uuid) and status = 'published'""",
        {"id": story_id},
    )
    if not story:
        raise ApiError(404, "not_found", "story not found")
    arts = await fetch_all(
        conn,
        """select a.id::text as id, o.slug as outlet_slug, o.name as outlet_name, a.url, a.title, a.excerpt,
                  a.published_at, a.lang
           from story_members sm join articles a on a.id = sm.article_id left join outlets o on o.id = a.outlet_id
           where sm.story_id = cast(:id as uuid) order by a.published_at nulls last""",
        {"id": story_id},
    )
    coverage = [await _coverage(conn, a) for a in arts]
    return {"story": story, "coverage": coverage}


async def _coverage(conn: AsyncConnection, art: dict[str, Any]) -> ArticleCoverage:
    summary = await fetch_one(
        conn,
        """select summary from analyses where article_id = cast(:a as uuid) and stage = 'summarise' and status = 'approved'
           order by reviewed_at desc limit 1""",
        {"a": art["id"]},
    )
    analysis = await fetch_one(
        conn,
        """select id::text as id from analyses where article_id = cast(:a as uuid) and stage = 'analyse' and status = 'approved'
           order by reviewed_at desc limit 1""",
        {"a": art["id"]},
    )
    stances: list[dict[str, Any]] = []
    techniques: dict[str, int] = {}
    if analysis:
        stances = await fetch_all(
            conn,
            """select p.slug as party_slug, p.abbreviation as party_abbreviation, s.score, s.reasoning
               from stances s join parties p on p.id = s.party_id where s.analysis_id = cast(:id as uuid)""",
            {"id": analysis["id"]},
        )
        for r in await fetch_all(
            conn,
            """select technique, count(*)::int as n from propaganda_spans
               where analysis_id = cast(:id as uuid) and coalesce(accepted, false) group by technique""",
            {"id": analysis["id"]},
        ):
            techniques[r["technique"]] = r["n"]
    claims = await fetch_all(
        conn,
        """select id::text as id, text, type::text as type, verdict::text as verdict, verdict_explanation
           from claims where article_id = cast(:a as uuid) and status = 'approved' and verdict is not null""",
        {"a": art["id"]},
    )
    return ArticleCoverage(
        **art,
        summary=summary["summary"] if summary else None,
        stances=[StanceOut(**s) for s in stances],
        propaganda_techniques=techniques,
        claims=[ClaimOut(**c) for c in claims],
    )


@router.get("/outlets", response_model=list[Outlet], dependencies=[Depends(cache(86400))])
async def outlets(conn: AsyncConnection = Depends(db)) -> list[dict[str, Any]]:
    return await fetch_all(conn, "select id::text as id, slug, name, domain, languages from outlets where active order by name")


# ------------------------------------------------------------------ web push (anonymous)


@router.get("/push/vapid-public-key")
async def vapid_public_key() -> dict[str, str]:
    key = get_settings().vapid_public_key
    if not key:
        raise ApiError(503, "push_not_configured", "VAPID keys are not set")
    return {"key": key}


@router.post("/push/subscribe")
async def push_subscribe(body: PushSubscribe) -> dict[str, list[str]]:
    """Store an anonymous push subscription for area topics. Only known browser push services are accepted."""
    if not endpoint_allowed(body.subscription.endpoint):
        raise ApiError(400, "endpoint_not_allowed", "unsupported push service")
    topics = valid_topics(body.topics)
    if not topics:
        raise ApiError(400, "no_topics", "subscribe to at least one area topic")
    async with transaction() as conn:
        row = await fetch_one(
            conn,
            """insert into push_subscriptions (endpoint, p256dh, auth, topics, lang)
               values (:e, :p, :a, :t, :l)
               on conflict (endpoint) do update set p256dh = excluded.p256dh, auth = excluded.auth, lang = excluded.lang,
                 topics = (select array(select distinct unnest(push_subscriptions.topics || excluded.topics)))[1:10],
                 failures = 0
               returning topics""",
            {"e": body.subscription.endpoint, "p": body.subscription.keys.p256dh, "a": body.subscription.keys.auth,
             "t": topics, "l": body.lang},
        )
    return {"topics": list(row["topics"]) if row else topics}


@router.post("/push/unsubscribe")
async def push_unsubscribe(body: PushUnsubscribe) -> dict[str, str]:
    async with transaction() as conn:
        if body.topics:
            await execute(
                conn,
                """update push_subscriptions set topics = array(select unnest(topics) except select unnest(cast(:t as text[])))
                   where endpoint = :e""",
                {"e": body.endpoint, "t": body.topics},
            )
            await execute(conn, "delete from push_subscriptions where endpoint = :e and cardinality(topics) = 0", {"e": body.endpoint})
        else:
            await execute(conn, "delete from push_subscriptions where endpoint = :e", {"e": body.endpoint})
    return {"status": "ok"}
