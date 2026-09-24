/**
 * Map layer definitions shared by the website (mapbox-gl via react-map-gl) and the future native app
 * (@rnmapbox/maps). Both read the Mapbox Style Spec, so these are plain JSON-able objects.
 *
 * Data joins: vector tiles carry a `code` property (geo_units.code) promoted to the feature id; metric values
 * are applied with feature-state { value, selected, hover } — no re-tiling when numbers change.
 */
import { outcomeRamp, sequentialRamp } from "@nazariya/tokens";

export type GeoLevel = "district" | "ac";
export type Expression = unknown[];

/** Minimal structural type for style layers (avoids a hard dependency on mapbox-gl types). */
export interface LayerSpec {
  id: string;
  type: "fill" | "line" | "circle" | "symbol";
  source: string;
  "source-layer"?: string;
  minzoom?: number;
  maxzoom?: number;
  filter?: Expression;
  layout?: Record<string, unknown>;
  paint?: Record<string, unknown>;
}

export const SOURCE_ID = "nazariya";
export const SOURCE_LAYER: Record<GeoLevel, string> = { district: "districts", ac: "acs" };
export const ROADS_SOURCE_LAYER = "roads";
export const PROMOTE_ID = { districts: "code", acs: "code" } as const;

/** Zoom bands: districts at state view, ACs once zoomed in, point layers when close. */
export const ZOOM: Record<GeoLevel | "points", { min: number; max: number }> = {
  district: { min: 4, max: 8.5 },
  ac: { min: 7, max: 13 },
  points: { min: 9, max: 22 },
};

export const UP_VIEW = { longitude: 80.9, latitude: 26.85, zoom: 5.6 } as const;
export const UP_BOUNDS: [[number, number], [number, number]] = [
  [77.0, 23.8],
  [84.7, 30.5],
];

export function tileUrl(base: string, state: string): string {
  return `${base.replace(/\/$/, "")}/${state.toLowerCase()}/{z}/{x}/{y}.mvt`;
}

/** Map layer menu. Keys match `metrics.key` in the database. */
export const METRIC_LAYERS = [
  { key: "crime_rate_ipc", group: "Safety", levels: ["district"] as GeoLevel[] },
  { key: "crime_cases_ipc", group: "Safety", levels: ["district"] as GeoLevel[] },
  { key: "crimes_against_women", group: "Safety", levels: ["district"] as GeoLevel[] },
  { key: "jjm_tap_coverage_pct", group: "Water", levels: ["district"] as GeoLevel[] },
  { key: "pmgsy_km_completed", group: "Roads", levels: ["district"] as GeoLevel[] },
  { key: "pmgsy_roads_completed", group: "Roads", levels: ["district"] as GeoLevel[] },
] as const;

export function quantileBreaks(values: number[], classes = 5): number[] {
  if (values.length === 0) return [];
  const v = [...values].sort((a, b) => a - b);
  const out: number[] = [];
  for (let i = 1; i < classes; i++) out.push(v[Math.min(v.length - 1, Math.floor((v.length * i) / classes))]!);
  return out;
}

/**
 * Colour ramp oriented so the darkest/most saturated end is always "worse" when the metric has a direction,
 * and plain sequential when it doesn't. Never party colours.
 */
export function rampFor(higherIsBetter: boolean | null | undefined, classes = 5): string[] {
  const base = sequentialRamp.slice(0, classes);
  if (higherIsBetter === null || higherIsBetter === undefined) return [...base];
  const steps = [outcomeRamp.worse, "#c9a3b2", outcomeRamp.similar, "#9cc2bc", outcomeRamp.better].slice(0, classes);
  return higherIsBetter ? steps : [...steps].reverse();
}

/** `step` expression over feature-state value; features without a value render as muted "no data". */
export function choroplethColor(breaks: number[], ramp: string[], noData = "#e6e2d8"): Expression {
  const step: unknown[] = ["step", ["feature-state", "value"], ramp[0]];
  breaks.forEach((b, i) => step.push(b, ramp[Math.min(i + 1, ramp.length - 1)]));
  return ["case", ["==", ["typeof", ["feature-state", "value"]], "number"], step, noData];
}

export function choroplethLayers(level: GeoLevel, breaks: number[], ramp: string[]): LayerSpec[] {
  const sl = SOURCE_LAYER[level];
  const z = ZOOM[level];
  return [
    {
      id: `${level}-fill`,
      type: "fill",
      source: SOURCE_ID,
      "source-layer": sl,
      minzoom: z.min,
      maxzoom: z.max,
      paint: {
        "fill-color": choroplethColor(breaks, ramp),
        "fill-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 0.92, 0.78],
      },
    },
    {
      id: `${level}-line`,
      type: "line",
      source: SOURCE_ID,
      "source-layer": sl,
      minzoom: z.min,
      maxzoom: z.max,
      paint: {
        "line-color": ["case", ["boolean", ["feature-state", "selected"], false], "#1c1b18", "#ffffff"],
        "line-width": ["case", ["boolean", ["feature-state", "selected"], false], 2.5, 0.6],
      },
    },
  ];
}

export interface LegendItem {
  color: string;
  label: string;
}

export function buildLegend(breaks: number[], ramp: string[], fmt: (n: number) => string): LegendItem[] {
  if (breaks.length === 0) return [];
  const items: LegendItem[] = [{ color: ramp[0]!, label: `< ${fmt(breaks[0]!)}` }];
  for (let i = 0; i < breaks.length - 1; i++) {
    items.push({ color: ramp[i + 1]!, label: `${fmt(breaks[i]!)} – ${fmt(breaks[i + 1]!)}` });
  }
  items.push({ color: ramp[breaks.length] ?? ramp[ramp.length - 1]!, label: `≥ ${fmt(breaks[breaks.length - 1]!)}` });
  return items;
}

/** PMGSY rural roads from the tiles (completed roads only), visible from district zoom. */
export function roadsLayer(): LayerSpec {
  return {
    id: "roads-line",
    type: "line",
    source: SOURCE_ID,
    "source-layer": ROADS_SOURCE_LAYER,
    minzoom: 7,
    paint: {
      "line-color": "#2f5d8a",
      "line-opacity": 0.7,
      "line-width": ["interpolate", ["linear"], ["zoom"], 7, 0.4, 12, 1.8],
    },
  };
}

/** Projects: solid = completed, dashed = under construction, red outline = stalled. */
export function projectLayers(sourceId = "projects"): LayerSpec[] {
  const status = ["get", "status"];
  return [
    {
      id: "projects-line",
      type: "line",
      source: sourceId,
      minzoom: 6,
      filter: ["==", ["geometry-type"], "LineString"],
      paint: {
        "line-color": ["match", status, "stalled", "#b3261e", "under_construction", "#a8650b", "#2f5d8a"],
        "line-width": 2.5,
        "line-dasharray": ["match", status, "under_construction", ["literal", [2, 1.5]], ["literal", [1, 0]]],
      },
    },
    {
      id: "projects-point",
      type: "circle",
      source: sourceId,
      minzoom: 7,
      filter: ["==", ["geometry-type"], "Point"],
      paint: {
        "circle-radius": 5,
        "circle-color": ["match", status, "stalled", "#b3261e", "under_construction", "#a8650b", "#2f5d8a"],
        "circle-stroke-color": "#ffffff",
        "circle-stroke-width": 1,
      },
    },
  ];
}

/** Clustered news points (GeoJSON source with cluster: true). */
export function newsLayers(sourceId = "news"): LayerSpec[] {
  return [
    {
      id: "news-clusters",
      type: "circle",
      source: sourceId,
      filter: ["has", "point_count"],
      paint: {
        "circle-color": "#2f5d8a",
        "circle-opacity": 0.85,
        "circle-radius": ["step", ["get", "point_count"], 12, 10, 16, 50, 22],
      },
    },
    {
      id: "news-count",
      type: "symbol",
      source: sourceId,
      filter: ["has", "point_count"],
      layout: { "text-field": ["get", "point_count_abbreviated"], "text-size": 12 },
      paint: { "text-color": "#ffffff" },
    },
    {
      id: "news-point",
      type: "circle",
      source: sourceId,
      filter: ["!", ["has", "point_count"]],
      paint: { "circle-color": "#2f5d8a", "circle-radius": 5, "circle-stroke-color": "#fff", "circle-stroke-width": 1 },
    },
  ];
}

/**
 * India's official boundary depiction. Classic Mapbox styles expose a `worldview` property on admin boundary
 * layers; we keep only features valid for the "IN" worldview. Verify visually after style changes.
 */
export function indiaWorldviewFilter(existing: Expression | null | undefined): Expression {
  const wv: Expression = ["match", ["get", "worldview"], ["all", "IN"], true, false];
  return existing ? ["all", existing, wv] : wv;
}

export const WORLDVIEW_LAYER_PREFIXES = ["admin-0-boundary", "admin-1-boundary"];
