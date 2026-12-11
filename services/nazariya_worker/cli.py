"""`nazariya` command-line tool for ops tasks.

  nazariya feeds-check            fetch + parse every feed once, mark verified/failed
  nazariya poll-now               enqueue all active feeds immediately
  nazariya llm-ping               heartbeat all LLM nodes and print status
  nazariya grant-role EMAIL ROLE  give an account an editorial role (creates the auth user if needed)
  nazariya geo-load FILE ...      load district / AC / PC boundaries from GeoJSON (DataMeet, LGD)
  nazariya geo-export ...         export simplified boundaries for tippecanoe (tiles)
  nazariya geo-alias NAME --district D   teach the matcher another spelling of a district
  nazariya load ncrb|jjm|pmgsy|mospi|all  load statistics (see README → Stats loaders)
  nazariya legal-load FILE ...    add the Constitution / an Act to the fact-check corpus
  nazariya setup-agents           create LangGraph checkpoint tables (once)
  nazariya factcheck CLAIM_ID     run the fact-check agent on one claim now
  nazariya vapid-keys             generate Web Push keys
  nazariya gnews-decode URL       resolve a Google News link (debugging)
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import typer

from nazariya_core.db import execute, fetch_all, transaction, vector_literal
from nazariya_core.net import BlockedURLError, FetchError, SafeFetcher

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.command("feeds-check")
def feeds_check() -> None:
    """Fetch and parse every feed once; print item counts and mark feeds verified."""
    from .stages.discover import parse_feed

    async def run() -> None:
        f = SafeFetcher()
        async with transaction() as conn:
            feeds = await fetch_all(conn, "select id::text as id, url, kind::text as kind from feeds order by url")
        for feed in feeds:
            try:
                res = await f.get(feed["url"])
                n = len(parse_feed(res.text, kind=feed["kind"]))
                ok = n > 0
                msg = f"{n} items"
            except (FetchError, BlockedURLError) as e:
                ok, msg = False, str(e)[:120]
            async with transaction() as conn:
                await execute(
                    conn,
                    "update feeds set verified = :ok, last_error = :err where id = cast(:id as uuid)",
                    {"ok": ok, "err": None if ok else msg, "id": feed["id"]},
                )
            typer.echo(f"{'OK  ' if ok else 'FAIL'} {feed['url']}  — {msg}")
        await f.aclose()

    asyncio.run(run())


@app.command("poll-now")
def poll_now() -> None:
    """Enqueue every active feed right away."""
    from .app import app as proc_app
    from .tasks import poll_feed

    async def run() -> None:
        async with proc_app.open_async():
            async with transaction() as conn:
                feeds = await fetch_all(conn, "select id::text as id from feeds where active")
            for feed in feeds:
                await poll_feed.defer_async(feed_id=feed["id"])
        typer.echo(f"enqueued {len(feeds)} feeds")

    asyncio.run(run())


@app.command("llm-ping")
def llm_ping() -> None:
    """Heartbeat every LLM node (local Ollama, Ollama Cloud, OpenRouter, Gemini, Claude)."""
    from nazariya_core.llm.router import LLMRouter

    async def run() -> None:
        r = LLMRouter()
        for node, status in (await r.heartbeat()).items():
            typer.echo(f"{node:14} {status}")
        await r.aclose()

    asyncio.run(run())


@app.command("grant-role")
def grant_role(
    email: str,
    role: str = typer.Argument("owner", help="reviewer | editor | data_admin | owner"),
) -> None:
    """Give an account an editorial role. Creates the Supabase Auth user first if it doesn't exist.

    Needs SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY (`pnpm bootstrap` fills both from the local Supabase).
    The admin then signs in with an email code; locally the code shows up in Mailpit (http://127.0.0.1:54324).
    """
    import httpx

    from nazariya_core.db import fetch_one
    from nazariya_core.settings import get_settings

    if role not in ("reviewer", "editor", "data_admin", "owner"):
        raise typer.BadParameter("role must be reviewer, editor, data_admin or owner")
    s = get_settings()
    email = email.strip().lower()

    async def run() -> None:
        async with transaction() as conn:
            row = await fetch_one(
                conn, "select id::text as id from auth.users where lower(email) = :e", {"e": email}
            )
        if row:
            user_id = row["id"]
        else:
            if not (s.supabase_url and s.supabase_service_role_key):
                raise typer.BadParameter("set SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY (pnpm bootstrap)")
            key = s.supabase_service_role_key
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.post(
                    s.supabase_url.rstrip("/") + "/auth/v1/admin/users",
                    headers={"apikey": key, "Authorization": f"Bearer {key}"},
                    json={"email": email, "email_confirm": True},
                )
            if resp.status_code >= 400:
                detail = f"HTTP {resp.status_code} {resp.text[:200]}"
                raise typer.BadParameter(f"could not create the auth user: {detail}")
            user_id = resp.json()["id"]
            typer.echo(f"created auth user {email}")
        async with transaction() as conn:
            await execute(
                conn,
                """insert into user_roles (user_id, role) values (cast(:u as uuid), cast(:r as app_role))
                   on conflict (user_id) do update set role = excluded.role""",
                {"u": user_id, "r": role},
            )
        typer.echo(f"{email} → {role} ({user_id})")

    asyncio.run(run())


def _slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


@app.command("geo-load")
def geo_load(
    file: Path,
    level: str = typer.Option(..., help="district | ac | pc"),
    state_code: str = typer.Option("UP"),
    code_prop: str = typer.Option(..., help="GeoJSON property holding the code (e.g. dt_code, AC_NO)"),
    name_prop: str = typer.Option(..., help="GeoJSON property holding the English name"),
    name_hi_prop: str | None = typer.Option(None),
    state_prop: str | None = typer.Option(None, help="Property to filter features by state (e.g. ST_NAME)"),
    state_value: str | None = typer.Option(None, help="Value of state_prop to keep (e.g. 'Uttar Pradesh')"),
) -> None:
    """Load boundaries from GeoJSON into geo_units (upsert). Polygons are stored as MultiPolygon, SRID 4326."""
    data = json.loads(file.read_text())
    features = data["features"]
    if state_prop and state_value:
        features = [f for f in features if str(f["properties"].get(state_prop, "")).strip().lower() == state_value.lower()]

    async def run() -> int:
        n = 0
        async with transaction() as conn:
            for f in features:
                props = f["properties"]
                code_raw = str(props[code_prop]).strip()
                code = f"{state_code}-{code_raw}" if level in ("ac", "pc") else code_raw
                name = str(props[name_prop]).strip().title()
                await execute(
                    conn,
                    """insert into geo_units (level, code, state_code, ac_no, name_en, name_hi, slug, geom, centroid, parent_id)
                       values (cast(:level as geo_level), :code, :state, :ac_no, :name, :name_hi, :slug,
                               ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326)),
                               ST_PointOnSurface(ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326)),
                               (select id from geo_units where level = 'state' and state_code = :state limit 1))
                       on conflict (level, code) do update
                         set name_en = excluded.name_en, name_hi = coalesce(excluded.name_hi, geo_units.name_hi),
                             geom = excluded.geom, centroid = excluded.centroid""",
                    {
                        "level": level,
                        "code": code,
                        "state": state_code,
                        "ac_no": int(code_raw) if level == "ac" and code_raw.isdigit() else None,
                        "name": name,
                        "name_hi": props.get(name_hi_prop) if name_hi_prop else None,
                        "slug": _slugify(name),
                        "geom": json.dumps(f["geometry"]),
                    },
                )
                n += 1
        return n

    typer.echo(f"loaded {asyncio.run(run())} {level} features")


@app.command("geo-export")
def geo_export(
    level: str = typer.Option(..., help="district | ac | pc"),
    state_code: str = typer.Option("UP"),
    out: Path = typer.Option(..., help="Output GeoJSON path (input for tippecanoe)"),
    simplify: float = typer.Option(0.0005, help="ST_SimplifyPreserveTopology tolerance in degrees"),
) -> None:
    """Export boundaries as GeoJSON with `code`, `name_en`, `name_hi` properties — the map joins data on `code`."""

    async def run() -> dict[str, object]:
        async with transaction() as conn:
            rows = await fetch_all(
                conn,
                """select code, name_en, name_hi, slug,
                          ST_AsGeoJSON(ST_SimplifyPreserveTopology(geom, :tol), 6) as geometry
                   from geo_units where level = cast(:level as geo_level) and state_code = :state and geom is not null""",
                {"tol": simplify, "level": level, "state": state_code},
            )
        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"code": r["code"], "name_en": r["name_en"], "name_hi": r["name_hi"], "slug": r["slug"]},
                    "geometry": json.loads(r["geometry"]),
                }
                for r in rows
            ],
        }

    fc = asyncio.run(run())
    out.write_text(json.dumps(fc, ensure_ascii=False))
    typer.echo(f"wrote {len(fc['features'])} {level} features to {out}")  # type: ignore[arg-type]


# ------------------------------------------------------------------ geo aliases


@app.command("geo-alias")
def geo_alias(name: str, district: str = typer.Option(..., help="District name as stored in geo_units"),
              state_code: str = typer.Option("UP")) -> None:
    """Add an alternate spelling so loaders match it (fixes 'Unmatched names' on the pipeline page)."""

    async def run() -> None:
        async with transaction() as conn:
            n = await execute(
                conn,
                """insert into geo_aliases (geo_unit_id, alias)
                   select id, :a from geo_units where level = 'district' and state_code = :s and lower(name_en) = lower(:d)
                   on conflict do nothing""",
                {"a": name, "s": state_code, "d": district},
            )
        typer.echo("added" if n else f"no district named {district!r} in {state_code}")

    asyncio.run(run())


# ------------------------------------------------------------------ stats loaders

load_app = typer.Typer(no_args_is_help=True, help="Load statistics into metric_values / crime_stats.")
app.add_typer(load_app, name="load")


@load_app.command("ncrb")
def load_ncrb_cmd(
    kind: str = typer.Option("ipc", help="ipc | women"),
    resource_id: str | None = typer.Option(None, help="data.gov.in resource id (default from settings)"),
    file: str | None = typer.Option(None, help="Local CSV/JSON instead of the API"),
    year: str | None = typer.Option(None, help="Year to load (default: latest in the data)"),
) -> None:
    """NCRB district-wise crime (Crime in India)."""
    from nazariya_core.settings import get_settings

    from .loaders.common import datagov_records, read_source
    from .loaders.ncrb import load_ncrb

    async def run() -> None:
        s = get_settings()
        rid = resource_id or (s.ncrb_women_resource_id if kind == "women" else s.ncrb_ipc_resource_id)
        if file:
            rows, _ = await read_source(file)
            source = file
        elif rid:
            rows = await datagov_records(rid, s.data_gov_in_api_key)
            source = f"data.gov.in:{rid}"
        else:
            raise typer.BadParameter("pass --file or --resource-id (or set NCRB_*_RESOURCE_ID)")
        parsed = await load_ncrb(rows, kind=kind, source=source, year=year)
        typer.echo(f"NCRB {kind} {parsed.year}: {len(parsed.totals)} districts loaded")

    asyncio.run(run())


@load_app.command("jjm")
def load_jjm_cmd(src: str | None = typer.Argument(None, help="CSV/JSON path or URL (default JJM_SOURCE_URL)"),
                 period: str | None = typer.Option(None)) -> None:
    """Jal Jeevan Mission tap-water coverage."""
    from nazariya_core.settings import get_settings

    from .loaders.common import read_source
    from .loaders.jjm import load_jjm

    async def run() -> None:
        source = src or get_settings().jjm_source_url
        if not source:
            raise typer.BadParameter("pass a file/URL or set JJM_SOURCE_URL")
        rows, _ = await read_source(source)
        parsed = await load_jjm(rows, source=source, period=period)
        typer.echo(f"JJM {parsed.period}: {len(parsed.coverage_pct)} districts, state {parsed.state_coverage()}%")

    asyncio.run(run())


@load_app.command("pmgsy")
def load_pmgsy_cmd(src: str | None = typer.Argument(None, help="CSV/GeoJSON path or URL (default PMGSY_SOURCE_URL)"),
                   export_roads: Path | None = typer.Option(None, help="Write completed roads GeoJSON for the tile build"),
                   period: str | None = typer.Option(None)) -> None:
    """PMGSY rural roads (completed km + count per district)."""
    from nazariya_core.settings import get_settings

    from .loaders.common import read_source
    from .loaders.pmgsy import load_pmgsy

    async def run() -> None:
        source = src or get_settings().pmgsy_source_url
        if not source:
            raise typer.BadParameter("pass a file/URL or set PMGSY_SOURCE_URL")
        rows, feats = await read_source(source)
        parsed = await load_pmgsy(rows, feats, source=source, period=period, export_geojson=export_roads)
        typer.echo(f"PMGSY: {len(parsed.km_completed)} districts, {sum(parsed.km_completed.values()):.0f} km completed")

    asyncio.run(run())


@load_app.command("mospi")
def load_mospi_cmd(dump: bool = typer.Option(False, help="Print PLFS metadata (to debug filter codes)")) -> None:
    """MoSPI PLFS unemployment rate + labour-force participation (UP and national)."""
    from .loaders.mospi import load_mospi

    for key, r in asyncio.run(load_mospi(dump=dump)).items():
        typer.echo(f"{key} {r['year']}: UP {r['up']}  India {r['india']}")


@load_app.command("all")
def load_all_cmd() -> None:
    """Run every loader that has a configured source (same as the monthly job)."""
    from .tasks import refresh_stats

    for name, status in asyncio.run(refresh_stats(timestamp=0)).items():
        typer.echo(f"{name:12} {status}")


# ------------------------------------------------------------------ fact-check agent


@app.command("legal-load")
def legal_load(
    file: Path,
    title: str = typer.Option(..., help='e.g. "Constitution of India" or "Bharatiya Nyaya Sanhita, 2023"'),
    kind: str = typer.Option("act", help="constitution | act | rules"),
    year: int | None = typer.Option(None),
    source_url: str | None = typer.Option(None, help="Official source (India Code / Legislative Department)"),
) -> None:
    """Chunk a plain-text law by Article/Section, embed it and store it for the fact-check agent."""
    from nazariya_core.legal import chunk_legal_text
    from nazariya_core.llm.router import LLMRouter

    chunks = chunk_legal_text(file.read_text(encoding="utf-8"), kind)
    if not chunks:
        raise typer.BadParameter("no numbered provisions found — is this plain text (pdftotext -layout)?")

    async def run() -> int:
        router = LLMRouter()
        async with transaction() as conn:
            doc = await fetch_all(
                conn,
                """insert into legal_docs (title, kind, year, source_url) values (:t, :k, :y, :u) returning id::text as id""",
                {"t": title, "k": kind, "y": year, "u": source_url},
            )
        doc_id = doc[0]["id"]
        n = 0
        for i in range(0, len(chunks), 16):
            batch = chunks[i : i + 16]
            vecs, _ = await router.embed([f"{title}, {c.ref}\n{c.text}" for c in batch])
            async with transaction() as conn:
                for c, v in zip(batch, vecs, strict=True):
                    await execute(
                        conn,
                        """insert into legal_chunks (doc_id, ref, text, embedding)
                           values (cast(:d as uuid), :r, :t, cast(:v as halfvec))""",
                        {"d": doc_id, "r": c.ref, "t": c.text, "v": vector_literal(v)},
                    )
                    n += 1
            typer.echo(f"  {n}/{len(chunks)}")
        await router.aclose()
        return n

    typer.echo(f"loaded {asyncio.run(run())} provisions from {title}")


@app.command("setup-agents")
def setup_agents() -> None:
    """Create LangGraph's Postgres checkpoint tables (run once per database)."""
    from nazariya_core.factcheck.graph import setup_checkpointer

    asyncio.run(setup_checkpointer())
    typer.echo("checkpoint tables ready")


@app.command("factcheck")
def factcheck(claim_id: str) -> None:
    """Run the fact-check agent on one claim now (stops at editor review)."""
    import httpx

    from nazariya_core.factcheck.graph import start_factcheck
    from nazariya_core.llm.router import LLMRouter

    async def run() -> str:
        async with httpx.AsyncClient(timeout=30) as http:
            return await start_factcheck(claim_id, LLMRouter(), http)

    typer.echo(f"paused for review: thread {asyncio.run(run())}")


# ------------------------------------------------------------------ push + misc


@app.command("vapid-keys")
def vapid_keys() -> None:
    """Generate Web Push (VAPID) keys. Put them in .env; the public key is also served to browsers."""
    from nazariya_core.push import generate_vapid_keys

    pub, priv = generate_vapid_keys()
    typer.echo(f"VAPID_PUBLIC_KEY={pub}\nVAPID_PRIVATE_KEY={priv}")


@app.command("gnews-decode")
def gnews_decode(url: str) -> None:
    """Resolve a news.google.com/rss/articles/… link to the publisher URL."""
    from .stages.gnews import GNewsDecoder

    typer.echo(asyncio.run(GNewsDecoder().decode(url)))


if __name__ == "__main__":
    app()
