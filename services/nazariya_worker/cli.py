"""`nazariya` command-line tool for ops tasks.

  nazariya feeds-check            fetch + parse every feed once, mark verified/failed
  nazariya poll-now               enqueue all active feeds immediately
  nazariya llm-ping               heartbeat all LLM nodes and print status
  nazariya geo-load FILE ...      load district / AC / PC boundaries from GeoJSON (DataMeet, LGD)
  nazariya geo-export ...         export simplified boundaries for tippecanoe (tiles)
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import typer

from nazariya_core.db import execute, fetch_all, transaction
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
    """Heartbeat every LLM node (local Ollama, Ollama Cloud, OpenRouter, Gemini)."""
    from nazariya_core.llm.router import LLMRouter

    async def run() -> None:
        r = LLMRouter()
        for node, status in (await r.heartbeat()).items():
            typer.echo(f"{node:14} {status}")
        await r.aclose()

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


if __name__ == "__main__":
    app()
