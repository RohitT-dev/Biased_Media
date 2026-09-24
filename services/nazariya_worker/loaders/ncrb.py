"""NCRB *Crime in India* district-wise tables (via data.gov.in resources or downloaded CSVs).

Writes every numeric crime-head column into `crime_stats`, the total into a metric
(`crime_cases_ipc` or `crimes_against_women`), and a rate per lakh when district population is known.
Police commissionerates are added to their district; GRP/railway and total rows are skipped.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from nazariya_core.db import execute, transaction
from nazariya_core.geo_match import DistrictResolver, is_state_row, normalise

from .common import LoaderError, LoaderRun, Row, find_col, load_context, to_number, upsert_metric_values

STATE_COLS = ["state_ut", "states_uts", "state_ut_name", "state_name", "state", "states"]
DISTRICT_COLS = ["district", "district_name", "districts", "police_district", "district_police_unit"]
YEAR_COLS = ["year", "years"]
TOTAL_IPC = ["total_cognizable_ipc_crimes", "total_ipc_crimes", "total_cognizable_crimes_ipc", "total_cognizable_crimes",
             "total_crimes", "total"]
TOTAL_WOMEN = ["total_crimes_against_women", "total_crime_against_women", "total"]
NON_HEAD = {"sl_no", "s_no", "sno", "id", "year", "years", "state_ut", "states_uts", "state_name", "state", "district",
            "district_name", "districts", "police_district", "category"}


@dataclass
class NcrbParsed:
    year: str
    totals: dict[str, float] = field(default_factory=dict)                     # geo_id → total cases
    heads: dict[str, dict[str, float]] = field(default_factory=dict)           # geo_id → head → cases
    state_total: float | None = None


def parse_ncrb(rows: list[Row], resolver: DistrictResolver, *, kind: str = "ipc", state_name: str = "uttar pradesh",
               year: str | None = None) -> NcrbParsed:
    if not rows:
        raise LoaderError("no rows")
    headers = list(rows[0].keys())
    state_col = find_col(headers, STATE_COLS, required=False)
    district_col = find_col(headers, DISTRICT_COLS, what="district")
    year_col = find_col(headers, YEAR_COLS, required=False)
    total_col = find_col(headers, TOTAL_WOMEN if kind == "women" else TOTAL_IPC, what="total")
    assert district_col and total_col

    if state_col:
        rows = [r for r in rows if normalise(str(r.get(state_col, ""))) == state_name]
        if not rows:
            raise LoaderError(f"no rows for state {state_name!r} in column {state_col}")
    years = sorted({str(r.get(year_col)).split(".")[0] for r in rows if year_col and r.get(year_col)})
    chosen = year or (years[-1] if years else None)
    if not chosen:
        raise LoaderError("no year column found; pass --year")
    if year_col:
        rows = [r for r in rows if str(r.get(year_col)).split(".")[0] == chosen]

    head_cols = [h for h in headers if h not in NON_HEAD and h not in (state_col, district_col, year_col)
                 and any(to_number(r.get(h)) is not None for r in rows[:5])]
    out = NcrbParsed(year=chosen)
    totals: dict[str, float] = defaultdict(float)
    heads: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in rows:
        name = str(r.get(district_col, "")).strip()
        if is_state_row(name) or normalise(name).startswith("total"):
            out.state_total = to_number(r.get(total_col))
            continue
        gid = resolver.resolve(name)
        if not gid:
            continue
        t = to_number(r.get(total_col))
        if t is not None:
            totals[gid] += t  # commissionerate + district rows add up
        for h in head_cols:
            v = to_number(r.get(h))
            if v is not None:
                heads[gid][h] += v
    out.totals = dict(totals)
    out.heads = {g: dict(h) for g, h in heads.items()}
    if out.state_total is None and totals:
        out.state_total = sum(totals.values())
    return out


async def load_ncrb(rows: list[Row], *, kind: str = "ipc", source: str, year: str | None = None) -> NcrbParsed:
    metric = "crimes_against_women" if kind == "women" else "crime_cases_ipc"
    async with LoaderRun(f"ncrb_{kind}", source) as run:
        async with transaction() as conn:
            ctx = await load_context(conn)
        parsed = parse_ncrb(rows, ctx.resolver, kind=kind, year=year)
        run.unmatched = ctx.resolver.report.unmatched
        async with transaction() as conn:
            values = dict(parsed.totals)
            if parsed.state_total is not None:
                values[ctx.state_geo_id] = parsed.state_total
            run.rows += await upsert_metric_values(conn, metric, values, parsed.year, source)
            if kind == "ipc" and ctx.populations:
                rates = {g: v / ctx.populations[g] * 1e5 for g, v in parsed.totals.items() if ctx.populations.get(g)}
                run.rows += await upsert_metric_values(conn, "crime_rate_ipc", rates, parsed.year, source)
            for gid, heads in parsed.heads.items():
                for head, cases in heads.items():
                    pop = ctx.populations.get(gid)
                    await execute(
                        conn,
                        """insert into crime_stats (geo_unit_id, year, crime_head, cases, rate_per_lakh, source_url)
                           values (cast(:g as uuid), :y, :h, :c, :r, :u)
                           on conflict (geo_unit_id, year, crime_head) do update
                             set cases = excluded.cases, rate_per_lakh = excluded.rate_per_lakh""",
                        {"g": gid, "y": int(parsed.year[:4]), "h": f"{kind}:{head}", "c": int(cases),
                         "r": cases / pop * 1e5 if pop else None, "u": source},
                    )
                    run.rows += 1
        run.message = f"year {parsed.year}, {len(parsed.totals)} districts"
    return parsed
