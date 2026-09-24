"""Jal Jeevan Mission — tap-water coverage per district (export of the JJM district dashboard, CSV or JSON).

Writes `jjm_tap_households` and `jjm_tap_coverage_pct` (computed when the file has no % column). These are
government-reported figures; the web UI labels them so.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from nazariya_core.db import transaction
from nazariya_core.geo_match import DistrictResolver, is_state_row, normalise

from .common import LoaderError, LoaderRun, Row, find_col, load_context, to_number, upsert_metric_values

STATE_COLS = ["state_name", "state", "statename"]
DISTRICT_COLS = ["district_name", "district", "districtname"]
TOTAL_COLS = ["total_households", "total_no_of_households", "total_hhs", "households_total", "total_hh"]
TAP_COLS = ["households_with_tap_water_connections", "hhs_with_tap_water", "tap_water_connections",
            "households_with_fhtc", "fhtc", "hhs_with_fhtc", "tap_connections"]
PCT_COLS = ["percentage_of_households_with_tap_water", "percent_hhs_with_tap_water", "coverage_percentage",
            "percentage", "coverage"]


@dataclass
class JjmParsed:
    period: str
    tap_households: dict[str, float] = field(default_factory=dict)
    total_households: dict[str, float] = field(default_factory=dict)
    coverage_pct: dict[str, float] = field(default_factory=dict)

    def state_coverage(self) -> float | None:
        """Household-weighted state coverage when counts exist, else the mean of district percentages."""
        both = [g for g in self.tap_households if self.total_households.get(g)]
        if both:
            return round(sum(self.tap_households[g] for g in both) / sum(self.total_households[g] for g in both) * 100, 2)
        if self.coverage_pct:
            return round(sum(self.coverage_pct.values()) / len(self.coverage_pct), 2)
        return None


def parse_jjm(rows: list[Row], resolver: DistrictResolver, *, state_name: str = "uttar pradesh",
              period: str | None = None) -> JjmParsed:
    if not rows:
        raise LoaderError("no rows")
    headers = list(rows[0].keys())
    state_col = find_col(headers, STATE_COLS, required=False)
    district_col = find_col(headers, DISTRICT_COLS, what="district")
    total_col = find_col(headers, TOTAL_COLS, required=False)
    tap_col = find_col(headers, TAP_COLS, required=False)
    pct_col = find_col(headers, PCT_COLS, required=False)
    if not tap_col and not pct_col:
        raise LoaderError(f"need a tap-connection count or a coverage % column; headers were: {headers}")
    if state_col:
        rows = [r for r in rows if normalise(str(r.get(state_col, ""))) == state_name]
    out = JjmParsed(period=period or date.today().strftime("%Y-%m"))
    for r in rows:
        name = str(r.get(district_col, "")).strip()
        if is_state_row(name):
            continue
        gid = resolver.resolve(name)
        if not gid:
            continue
        total = to_number(r.get(total_col)) if total_col else None
        tap = to_number(r.get(tap_col)) if tap_col else None
        pct = to_number(r.get(pct_col)) if pct_col else None
        if pct is None and tap is not None and total:
            pct = tap / total * 100
        if tap is not None:
            out.tap_households[gid] = tap
        if total:
            out.total_households[gid] = total
        if pct is not None:
            out.coverage_pct[gid] = round(min(pct, 100.0), 2)
    return out


async def load_jjm(rows: list[Row], *, source: str, period: str | None = None) -> JjmParsed:
    async with LoaderRun("jjm", source) as run:
        async with transaction() as conn:
            ctx = await load_context(conn)
        parsed = parse_jjm(rows, ctx.resolver, period=period)
        run.unmatched = ctx.resolver.report.unmatched
        async with transaction() as conn:
            run.rows += await upsert_metric_values(conn, "jjm_tap_households", parsed.tap_households, parsed.period, source)
            run.rows += await upsert_metric_values(conn, "jjm_tap_coverage_pct", parsed.coverage_pct, parsed.period, source)
            state_pct = parsed.state_coverage()
            if state_pct is not None:
                await upsert_metric_values(conn, "jjm_tap_coverage_pct", {ctx.state_geo_id: state_pct}, parsed.period, source)
        run.message = f"{len(parsed.coverage_pct)} districts, period {parsed.period}"
    return parsed
