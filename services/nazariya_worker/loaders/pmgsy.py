"""PMGSY rural roads (GeoSadak open data: CSV or GeoJSON).

Aggregates completed road length and count per district into `pmgsy_km_completed` / `pmgsy_roads_completed`.
When the file has geometry but no length column, length is computed from the line geometry. Optionally writes a
slimmed GeoJSON of the roads for the tile build (`infra/tiles/build.sh` picks up `roads.geojson`).
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from nazariya_core.db import transaction
from nazariya_core.geo_match import DistrictResolver, normalise

from .common import LoaderError, LoaderRun, Row, find_col, load_context, to_number, upsert_metric_values

STATE_COLS = ["state_name", "state", "st_name", "statename"]
DISTRICT_COLS = ["district_name", "district", "dist_name", "district_n", "districtname"]
LENGTH_COLS = ["road_length", "length_km", "len_km", "road_len", "roadlength", "sanctioned_length", "length"]
STATUS_COLS = ["status", "road_status", "completion_status", "work_status"]
COMPLETED = ("complete", "completed", "c")


def line_length_km(geometry: dict[str, Any] | None) -> float:
    """Haversine length of a (Multi)LineString in km."""
    if not geometry:
        return 0.0
    coords = geometry.get("coordinates") or []
    lines = coords if geometry.get("type") == "MultiLineString" else [coords] if geometry.get("type") == "LineString" else []
    total = 0.0
    for line in lines:
        for (lon1, lat1, *_), (lon2, lat2, *_) in zip(line, line[1:], strict=False):
            p1, p2 = math.radians(lat1), math.radians(lat2)
            dphi, dl = p2 - p1, math.radians(lon2 - lon1)
            a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
            total += 6371.0088 * 2 * math.asin(math.sqrt(a))
    return total


@dataclass
class PmgsyParsed:
    period: str
    km_completed: dict[str, float] = field(default_factory=dict)
    roads_completed: dict[str, float] = field(default_factory=dict)
    features_for_tiles: list[dict[str, Any]] = field(default_factory=list)


def parse_pmgsy(rows: list[Row], features: list[dict[str, Any]] | None, resolver: DistrictResolver, *,
                state_name: str = "uttar pradesh", period: str | None = None, keep_features: bool = False) -> PmgsyParsed:
    if not rows:
        raise LoaderError("no rows")
    headers = list(rows[0].keys())
    state_col = find_col(headers, STATE_COLS, required=False)
    district_col = find_col(headers, DISTRICT_COLS, what="district")
    length_col = find_col(headers, LENGTH_COLS, required=False)
    status_col = find_col(headers, STATUS_COLS, required=False)
    if not length_col and not features:
        raise LoaderError(f"need a road length column or GeoJSON geometry; headers were: {headers}")
    km: dict[str, float] = defaultdict(float)
    count: dict[str, float] = defaultdict(float)
    out = PmgsyParsed(period=period or f"cumulative-{date.today():%Y-%m}")
    for i, r in enumerate(rows):
        if state_col and normalise(str(r.get(state_col, ""))) != state_name:
            continue
        if status_col and not str(r.get(status_col, "")).strip().lower().startswith(COMPLETED):
            continue
        gid = resolver.resolve(str(r.get(district_col, "")))
        if not gid:
            continue
        geom = features[i].get("geometry") if features else None
        length = to_number(r.get(length_col)) if length_col else None
        if length is None:
            length = line_length_km(geom)
        elif length > 500:  # some exports use metres
            length = length / 1000
        km[gid] += length
        count[gid] += 1
        if keep_features and geom:
            out.features_for_tiles.append(
                {"type": "Feature", "geometry": geom, "properties": {"status": "completed", "km": round(length, 2)}}
            )
    out.km_completed = {g: round(v, 1) for g, v in km.items()}
    out.roads_completed = dict(count)
    return out


async def load_pmgsy(rows: list[Row], features: list[dict[str, Any]] | None, *, source: str,
                     period: str | None = None, export_geojson: Path | None = None) -> PmgsyParsed:
    async with LoaderRun("pmgsy", source) as run:
        async with transaction() as conn:
            ctx = await load_context(conn)
        parsed = parse_pmgsy(rows, features, ctx.resolver, period=period, keep_features=export_geojson is not None)
        run.unmatched = ctx.resolver.report.unmatched
        async with transaction() as conn:
            run.rows += await upsert_metric_values(conn, "pmgsy_km_completed", parsed.km_completed, parsed.period, source)
            run.rows += await upsert_metric_values(conn, "pmgsy_roads_completed", parsed.roads_completed, parsed.period, source)
            if parsed.km_completed:
                await upsert_metric_values(
                    conn, "pmgsy_km_completed", {ctx.state_geo_id: round(sum(parsed.km_completed.values()), 1)},
                    parsed.period, source,
                )
        if export_geojson is not None:
            export_geojson.write_text(json.dumps({"type": "FeatureCollection", "features": parsed.features_for_tiles}))
        run.message = f"{len(parsed.km_completed)} districts, {sum(parsed.roads_completed.values()):.0f} roads"
    return parsed
