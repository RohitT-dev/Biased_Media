"""Shared loader plumbing: read CSV / JSON / GeoJSON / data.gov.in, find columns, match districts, write metrics.

Government datasets change column names between releases, so loaders detect columns from candidate lists and fail
loudly (with the headers they saw) instead of loading the wrong numbers.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from nazariya_core.db import execute, fetch_all, fetch_one, transaction
from nazariya_core.geo_match import DistrictResolver
from nazariya_core.logging import get_logger

log = get_logger(__name__)

Row = dict[str, Any]
DATAGOV_API = "https://api.data.gov.in/resource/{rid}"


class LoaderError(Exception):
    pass


def norm_header(h: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", h.strip().lower())).strip("_")


def normalise_rows(rows: Iterable[dict[str, Any]]) -> list[Row]:
    return [{norm_header(str(k)): v for k, v in r.items()} for r in rows]


def find_col(headers: Iterable[str], candidates: list[str], *, required: bool = True, what: str = "") -> str | None:
    """Exact normalised match first, then 'header contains candidate'."""
    hs = list(headers)
    for c in candidates:
        if norm_header(c) in hs:
            return norm_header(c)
    for c in candidates:
        nc = norm_header(c)
        for h in hs:
            if nc and nc in h:
                return h
    if required:
        raise LoaderError(f"could not find a {what or candidates[0]} column; headers were: {hs}")
    return None


def to_number(v: Any) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").replace("%", "")
    if s in ("", "-", "--", "NA", "N.A.", "na", "n/a", "nil", "Nil", "NR"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


async def read_source(src: str) -> tuple[list[Row], list[dict[str, Any]] | None]:
    """Read a local path or URL. Returns (rows, geojson_features_or_None)."""
    if re.match(r"^https?://", src):
        async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
            resp = await client.get(src, headers={"User-Agent": "NazariyaBot/0.1 (public data loader)"})
            resp.raise_for_status()
            text = resp.text
        name = src.split("?")[0].lower()
    else:
        path = Path(src).expanduser()
        text = path.read_text(encoding="utf-8-sig")
        name = path.name.lower()
    return parse_text(text, name)


def parse_text(text: str, name: str = "") -> tuple[list[Row], list[dict[str, Any]] | None]:
    stripped = text.lstrip()
    if name.endswith((".json", ".geojson")) or stripped.startswith(("{", "[")):
        data = json.loads(text)
        if isinstance(data, dict) and data.get("type") == "FeatureCollection":
            feats = data.get("features", [])
            return normalise_rows(f.get("properties") or {} for f in feats), feats
        if isinstance(data, dict) and "records" in data:  # data.gov.in
            return normalise_rows(data["records"]), None
        if isinstance(data, dict) and "data" in data and isinstance(data["data"], list):
            return normalise_rows(data["data"]), None
        if isinstance(data, list):
            return normalise_rows(data), None
        raise LoaderError("unrecognised JSON shape")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return normalise_rows(csv.DictReader(io.StringIO(text), dialect=dialect)), None


async def datagov_records(resource_id: str, api_key: str, *, filters: dict[str, str] | None = None) -> list[Row]:
    """All records of a data.gov.in resource (paginated, 500 per page)."""
    if not api_key:
        raise LoaderError("DATA_GOV_IN_API_KEY is not set")
    out: list[Row] = []
    offset = 0
    async with httpx.AsyncClient(timeout=60) as client:
        while True:
            params: dict[str, Any] = {"api-key": api_key, "format": "json", "offset": offset, "limit": 500}
            for k, v in (filters or {}).items():
                params[f"filters[{k}]"] = v
            resp = await client.get(DATAGOV_API.format(rid=resource_id), params=params)
            resp.raise_for_status()
            data = resp.json()
            recs = data.get("records") or []
            out += normalise_rows(recs)
            total = int(data.get("total") or 0)
            offset += len(recs)
            if not recs or offset >= total:
                break
    return out


# ------------------------------------------------------------------ DB helpers


@dataclass
class LoadContext:
    state_code: str
    state_geo_id: str
    resolver: DistrictResolver
    populations: dict[str, int] = field(default_factory=dict)


async def load_context(conn: AsyncConnection, state_code: str = "UP") -> LoadContext:
    state = await fetch_one(
        conn, "select id::text as id from geo_units where level = 'state' and state_code = :s", {"s": state_code}
    )
    if not state:
        raise LoaderError(f"state {state_code} missing from geo_units (run supabase seed)")
    districts = await fetch_all(
        conn,
        "select id::text as id, name_en, population from geo_units where level = 'district' and state_code = :s",
        {"s": state_code},
    )
    if not districts:
        raise LoaderError("no districts loaded yet — run `nazariya geo-load … --level district` first")
    aliases = await fetch_all(
        conn,
        """select a.alias, g.name_en from geo_aliases a join geo_units g on g.id = a.geo_unit_id
           where g.state_code = :s""",
        {"s": state_code},
    )
    return LoadContext(
        state_code=state_code,
        state_geo_id=state["id"],
        resolver=DistrictResolver({d["name_en"]: d["id"] for d in districts}, {a["alias"]: a["name_en"] for a in aliases}),
        populations={d["id"]: int(d["population"]) for d in districts if d["population"]},
    )


async def metric_id(conn: AsyncConnection, key: str) -> str:
    row = await fetch_one(conn, "select id::text as id from metrics where key = :k", {"k": key})
    if not row:
        raise LoaderError(f"metric {key!r} is not defined (apply migrations)")
    return str(row["id"])


async def upsert_metric_values(
    conn: AsyncConnection, key: str, values: dict[str, float], period: str, source_url: str | None
) -> int:
    mid = await metric_id(conn, key)
    for geo_id, value in values.items():
        await execute(
            conn,
            """insert into metric_values (metric_id, geo_unit_id, period, value, source_url, updated_at)
               values (cast(:m as uuid), cast(:g as uuid), :p, :v, :u, now())
               on conflict (metric_id, geo_unit_id, period) do update
                 set value = excluded.value, source_url = excluded.source_url, updated_at = now()""",
            {"m": mid, "g": geo_id, "p": period, "v": value, "u": source_url},
        )
    return len(values)


async def upsert_benchmark(conn: AsyncConnection, key: str, value: float, period: str, source_url: str | None) -> None:
    mid = await metric_id(conn, key)
    await execute(
        conn,
        """insert into metric_benchmarks (metric_id, scope, period, value, source_url)
           values (cast(:m as uuid), 'national', :p, :v, :u)
           on conflict (metric_id, scope, period) do update set value = excluded.value, updated_at = now()""",
        {"m": mid, "p": period, "v": value, "u": source_url},
    )


class LoaderRun:
    """Context manager that records a loader run (shown on the admin pipeline page)."""

    def __init__(self, loader: str, source: str | None) -> None:
        self.loader, self.source = loader, source
        self.rows = 0
        self.unmatched: list[str] = []
        self.message = ""
        self.run_id: int | None = None

    async def __aenter__(self) -> LoaderRun:
        async with transaction() as conn:
            row = await fetch_one(
                conn,
                "insert into loader_runs (loader, source) values (:l, :s) returning id",
                {"l": self.loader, "s": self.source},
            )
        self.run_id = int(row["id"]) if row else None
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        ok = exc is None
        async with transaction() as conn:
            await execute(
                conn,
                """update loader_runs set finished_at = now(), ok = :ok, rows_written = :n, unmatched = :u, message = :m
                   where id = :id""",
                {"ok": ok, "n": self.rows, "u": sorted(set(self.unmatched))[:200],
                 "m": (str(exc)[:1000] if exc else self.message[:1000]), "id": self.run_id},
            )
        log.info("loader_finished", loader=self.loader, ok=ok, rows=self.rows, unmatched=len(set(self.unmatched)))
