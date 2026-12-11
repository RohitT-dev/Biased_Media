"use client";

import "mapbox-gl/dist/mapbox-gl.css";

import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Map, { Layer, NavigationControl, Source, type LayerProps, type MapMouseEvent, type MapRef } from "react-map-gl/mapbox";

import { useChoropleth, useScorecard, useUnits } from "@nazariya/api-client/react";
import { formatMetric } from "@nazariya/core";
import type { Lang } from "@nazariya/i18n";
import {
  METRIC_LAYERS,
  PROMOTE_ID,
  SOURCE_ID,
  SOURCE_LAYER,
  UP_BOUNDS,
  UP_VIEW,
  WORLDVIEW_LAYER_PREFIXES,
  buildLegend,
  choroplethLayers,
  indiaWorldviewFilter,
  rampFor,
  roadsLayer,
  tileUrl,
  type Expression,
  type GeoLevel,
} from "@nazariya/map-config";

import { browserApi } from "@/lib/api";

import { Scorecard } from "./Scorecard";

const TOKEN = process.env.NEXT_PUBLIC_MAPBOX_TOKEN ?? "";
const TILES = process.env.NEXT_PUBLIC_TILES_BASE_URL ?? "";

/**
 * God's-eye map: choropleth by district/AC, metric picker, click → scorecard side panel (bottom sheet on mobile).
 * URL is the state (?metric=&level=&sel=) so every view is shareable. The map is never the only way to the data:
 * "View as table" lists the same values.
 */
export function MapView({ state, lang }: { state: string; lang: Lang }) {
  const router = useRouter();
  const params = useSearchParams();
  const mapRef = useRef<MapRef>(null);
  const [loaded, setLoaded] = useState(false);
  const [showTable, setShowTable] = useState(false);

  const level = (params.get("level") === "ac" ? "ac" : "district") as GeoLevel;
  const metric = params.get("metric") ?? METRIC_LAYERS[0].key;
  const selectedCode = params.get("sel");
  const showRoads = params.get("roads") === "1";

  const setParam = useCallback(
    (patch: Record<string, string | null>) => {
      const next = new URLSearchParams(params.toString());
      for (const [k, v] of Object.entries(patch)) (v === null ? next.delete(k) : next.set(k, v));
      router.replace(`?${next.toString()}`, { scroll: false });
    },
    [params, router],
  );

  const choropleth = useChoropleth(browserApi, metric, level, state);
  const units = useUnits(browserApi, state, level);
  const unitByCode = useMemo(() => new globalThis.Map((units.data ?? []).map((u) => [u.code, u])), [units.data]);
  const selectedUnit = selectedCode ? unitByCode.get(selectedCode) : undefined;
  const scorecard = useScorecard(browserApi, selectedUnit?.id ?? null);

  const ramp = useMemo(() => rampFor(choropleth.data?.metric.higher_is_better), [choropleth.data]);
  const layers = useMemo(() => choroplethLayers(level, choropleth.data?.breaks ?? [], ramp), [level, choropleth.data, ramp]);
  const legend = useMemo(
    () => buildLegend(choropleth.data?.breaks ?? [], ramp, (n) => formatMetric(n, choropleth.data?.metric.unit)),
    [choropleth.data, ramp],
  );

  // Push metric values into feature-state (no re-tiling, no React re-render of the map).
  useEffect(() => {
    const map = mapRef.current?.getMap();
    if (!map || !loaded || !choropleth.data) return;
    const sourceLayer = SOURCE_LAYER[level];
    map.removeFeatureState({ source: SOURCE_ID, sourceLayer });
    for (const [code, value] of Object.entries(choropleth.data.values)) {
      map.setFeatureState({ source: SOURCE_ID, sourceLayer, id: code }, { value });
    }
    if (selectedCode) map.setFeatureState({ source: SOURCE_ID, sourceLayer, id: selectedCode }, { selected: true });
  }, [loaded, choropleth.data, level, selectedCode]);

  const onLoad = useCallback(() => {
    const map = mapRef.current?.getMap();
    if (map) {
      // India's official boundary depiction on the base map.
      for (const layer of map.getStyle().layers ?? []) {
        if (WORLDVIEW_LAYER_PREFIXES.some((p) => layer.id.startsWith(p))) {
          map.setFilter(layer.id, indiaWorldviewFilter(map.getFilter(layer.id) as Expression | null) as never);
        }
      }
    }
    setLoaded(true);
  }, []);

  const onClick = useCallback(
    (e: MapMouseEvent) => {
      const f = e.features?.[0] as { id?: string | number; properties?: Record<string, unknown> | null } | undefined;
      const code = f?.id ?? f?.properties?.code;
      setParam({ sel: code ? String(code) : null });
    },
    [setParam],
  );

  const tableRows = useMemo(() => {
    const values = choropleth.data?.values ?? {};
    return (units.data ?? [])
      .map((u) => ({ unit: u, value: values[u.code] }))
      .sort((a, b) => (b.value ?? -Infinity) - (a.value ?? -Infinity));
  }, [units.data, choropleth.data]);

  const canRenderMap = Boolean(TOKEN && TILES);

  return (
    <div className="grid gap-4 md:grid-cols-[1fr_380px]">
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <label className="flex items-center gap-2">
            <span className="text-[var(--color-ink-muted)]">{lang === "hi" ? "दिखाएँ" : "Show"}</span>
            <select
              className="rounded-md border border-[var(--color-line)] bg-[var(--color-surface)] px-2 py-1"
              value={metric}
              onChange={(e) => setParam({ metric: e.target.value })}
            >
              {METRIC_LAYERS.map((m) => (
                <option key={m.key} value={m.key}>
                  {m.group}: {m.key.replaceAll("_", " ")}
                </option>
              ))}
            </select>
          </label>
          <div role="group" aria-label="Level" className="flex overflow-hidden rounded-md border border-[var(--color-line)]">
            {(["district", "ac"] as const).map((l) => (
              <button
                key={l}
                type="button"
                aria-pressed={level === l}
                className={`px-3 py-1 ${level === l ? "bg-[var(--color-accent)] text-white" : "bg-[var(--color-surface)]"}`}
                onClick={() => setParam({ level: l, sel: null })}
              >
                {l === "district" ? (lang === "hi" ? "ज़िले" : "Districts") : lang === "hi" ? "विधानसभा" : "Constituencies"}
              </button>
            ))}
          </div>
          <label className="flex items-center gap-1">
            <input type="checkbox" checked={showRoads} onChange={(e) => setParam({ roads: e.target.checked ? "1" : null })} />
            {lang === "hi" ? "ग्रामीण सड़कें" : "Rural roads"}
          </label>
          <button type="button" className="ml-auto underline" onClick={() => setShowTable((s) => !s)}>
            {showTable ? (lang === "hi" ? "नक्शा देखें" : "Show map") : lang === "hi" ? "तालिका देखें" : "View as table"}
          </button>
        </div>

        {showTable || !canRenderMap ? (
          <div className="card max-h-[70dvh] overflow-auto">
            {!canRenderMap ? (
              <p className="border-b border-[var(--color-line)] p-3 text-sm text-[var(--color-warn)]">
                Map disabled: set NEXT_PUBLIC_MAPBOX_TOKEN and NEXT_PUBLIC_TILES_BASE_URL.
              </p>
            ) : null}
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-[var(--color-surface-muted)] text-left">
                <tr>
                  <th className="p-2">{level === "ac" ? "Constituency" : "District"}</th>
                  <th className="p-2 text-right">{choropleth.data?.metric.name_en ?? metric}</th>
                </tr>
              </thead>
              <tbody>
                {tableRows.map(({ unit, value }) => (
                  <tr
                    key={unit.id}
                    className={`cursor-pointer border-t border-[var(--color-line)] ${unit.code === selectedCode ? "bg-[var(--color-surface-muted)]" : ""}`}
                    onClick={() => setParam({ sel: unit.code })}
                  >
                    <td className="p-2">{lang === "hi" && unit.name_hi ? unit.name_hi : unit.name_en}</td>
                    <td className="p-2 text-right">{value === undefined ? "—" : formatMetric(value, choropleth.data?.metric.unit)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="card relative h-[70dvh] overflow-hidden">
            <Map
              ref={mapRef}
              mapboxAccessToken={TOKEN}
              initialViewState={UP_VIEW}
              maxBounds={[
                [UP_BOUNDS[0][0] - 3, UP_BOUNDS[0][1] - 3],
                [UP_BOUNDS[1][0] + 3, UP_BOUNDS[1][1] + 3],
              ]}
              mapStyle="mapbox://styles/mapbox/light-v11"
              interactiveLayerIds={[`${level}-fill`]}
              onLoad={onLoad}
              onClick={onClick}
              cursor="pointer"
            >
              <NavigationControl position="top-right" showCompass={false} />
              <Source id={SOURCE_ID} type="vector" tiles={[tileUrl(TILES, state)]} promoteId={PROMOTE_ID} minzoom={4} maxzoom={12}>
                {layers.map((l) => (
                  <Layer key={l.id} {...(l as unknown as LayerProps)} />
                ))}
                {showRoads ? <Layer {...(roadsLayer() as unknown as LayerProps)} /> : null}
              </Source>
            </Map>
            {legend.length > 0 ? (
              <div className="absolute bottom-3 left-3 rounded-md bg-[var(--color-surface)]/95 p-2 text-xs shadow">
                <p className="mb-1 font-medium">{choropleth.data?.metric.name_en}</p>
                {legend.map((i) => (
                  <p key={i.label} className="flex items-center gap-2">
                    <span className="inline-block h-3 w-4 rounded-sm" style={{ background: i.color }} />
                    {i.label}
                  </p>
                ))}
              </div>
            ) : null}
          </div>
        )}
        {choropleth.data ? (
          <p className="text-xs text-[var(--color-ink-muted)]">
            Source: {choropleth.data.metric.source}
            {choropleth.data.period ? ` · ${choropleth.data.period}` : ""}
            {choropleth.data.metric.govt_reported ? " · Govt-reported" : ""}
          </p>
        ) : null}
      </div>

      <aside
        aria-live="polite"
        className="card fixed inset-x-0 bottom-14 z-10 max-h-[55dvh] overflow-auto rounded-b-none p-4 md:static md:max-h-none md:rounded-b-[var(--radius-card)]"
        hidden={!selectedCode}
      >
        {scorecard.data ? (
          <>
            <Scorecard data={scorecard.data} lang={lang} compact />
            <a className="mt-4 block text-sm underline" href={`/${state.toLowerCase()}/${level}/${scorecard.data.unit.slug}`}>
              {lang === "hi" ? "पूरा पेज खोलें" : "Open full page"} →
            </a>
          </>
        ) : (
          <p className="text-sm text-[var(--color-ink-muted)]">{scorecard.isLoading ? "Loading…" : "Select an area"}</p>
        )}
      </aside>
    </div>
  );
}
