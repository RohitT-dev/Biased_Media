"""MoSPI PLFS (jobs): unemployment rate and labour-force participation for UP + national benchmark.

Uses the official `esankhyiki` client (pip: mospi-esankhyiki). Filter codes are dataset-specific, so we discover
them from `get_metadata` by label instead of hard-coding numbers. `nazariya load mospi --dump` prints the metadata
if a label ever stops matching.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable
from typing import Any

from nazariya_core.db import transaction
from nazariya_core.logging import get_logger

from .common import LoaderError, LoaderRun, load_context, to_number, upsert_benchmark, upsert_metric_values

log = get_logger(__name__)
SOURCE_URL = "https://esankhyiki.mospi.gov.in/catalogue-main"

# (metric key, indicator label pattern)
INDICATORS = [
    ("unemployment_rate", re.compile(r"unemployment rate", re.I)),
    ("lfpr", re.compile(r"labour force participation", re.I)),
]


def iter_options(obj: Any) -> Iterable[dict[str, Any]]:
    """Yield every dict in a nested metadata structure (lists/dicts of {code, name} options)."""
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from iter_options(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from iter_options(v)


def _label(d: dict[str, Any]) -> str:
    for k in ("name", "label", "description", "value", "title"):
        if isinstance(d.get(k), str):
            return d[k]
    return " ".join(str(v) for v in d.values() if isinstance(v, str))


def _code(d: dict[str, Any], prefer: str | None = None) -> Any:
    if prefer and prefer in d:
        return d[prefer]
    for k, v in d.items():
        if k.endswith("code") or k == "code" or k == "id":
            return v
    return None


def find_code(meta: Any, key_hint: str, pattern: re.Pattern[str]) -> Any:
    """Find the code for an option whose label matches `pattern`, preferring dicts that mention `key_hint`."""
    candidates = [d for d in iter_options(meta) if pattern.search(_label(d))]
    for d in candidates:
        if any(key_hint in k for k in d):
            return _code(d, key_hint)
    return _code(candidates[0]) if candidates else None


def latest_year(meta: Any) -> str | None:
    years = sorted({_label(d) for d in iter_options(meta) if re.fullmatch(r"\d{4}-\d{2}", _label(d).strip())})
    return years[-1] if years else None


def extract_value(rows: Any) -> float | None:
    if isinstance(rows, dict):
        rows = rows.get("data") or rows.get("records") or [rows]
    for r in rows or []:
        for k in ("value", "Value", "indicator_value", "estimate", "val"):
            v = to_number(r.get(k)) if isinstance(r, dict) else None
            if v is not None:
                return v
    return None


def _fetch_blocking(dump: bool = False) -> dict[str, dict[str, Any]]:
    import esankhyiki  # imported lazily: optional dependency

    indicators = esankhyiki.get_indicators("PLFS")
    if dump:
        print(indicators)  # noqa: T201
    results: dict[str, dict[str, Any]] = {}
    for key, pattern in INDICATORS:
        ind_code = find_code(indicators, "indicator_code", pattern)
        if ind_code is None:
            raise LoaderError(f"PLFS indicator matching {pattern.pattern!r} not found (run with --dump)")
        meta = esankhyiki.get_metadata("PLFS", indicator_code=ind_code, frequency_code=1)
        if dump:
            print(key, meta)  # noqa: T201
        year = latest_year(meta)
        common = {
            "indicator_code": ind_code,
            "frequency_code": 1,
            "year": year,
            "gender_code": find_code(meta, "gender_code", re.compile(r"^(person|total|all)", re.I)),
            "age_code": find_code(meta, "age_code", re.compile(r"15 (years )?(and|&) above|15\+", re.I)),
            "sector_code": find_code(meta, "sector_code", re.compile(r"rural\s*\+\s*urban|total|combined", re.I)),
        }
        state = find_code(meta, "state_code", re.compile(r"^uttar pradesh$", re.I))
        india = find_code(meta, "state_code", re.compile(r"all india|^india$", re.I)) or 99
        if None in (year, state) or None in common.values():
            raise LoaderError(f"could not resolve PLFS filters for {key}: year={year} state={state} {common}")
        up_val = extract_value(esankhyiki.get_data("PLFS", {**common, "state_code": state}, format="dict"))
        in_val = extract_value(esankhyiki.get_data("PLFS", {**common, "state_code": india}, format="dict"))
        results[key] = {"year": year, "up": up_val, "india": in_val}
    return results


async def load_mospi(*, dump: bool = False) -> dict[str, dict[str, Any]]:
    async with LoaderRun("mospi_plfs", SOURCE_URL) as run:
        results = await asyncio.to_thread(_fetch_blocking, dump)
        async with transaction() as conn:
            ctx = await load_context(conn)
            for key, r in results.items():
                if r["up"] is not None:
                    run.rows += await upsert_metric_values(conn, key, {ctx.state_geo_id: r["up"]}, r["year"], SOURCE_URL)
                if r["india"] is not None:
                    await upsert_benchmark(conn, key, r["india"], r["year"], SOURCE_URL)
        run.message = ", ".join(f"{k} {v['year']}: UP {v['up']} / India {v['india']}" for k, v in results.items())
    return results
