"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import type { ModelRoute, RouteUpsert, RoutingMode } from "@nazariya/api-client";
import { qk } from "@nazariya/api-client";
import { ROUTING_MODES, formatRelative } from "@nazariya/core";

import { useMe } from "@/components/AuthGate";
import { api } from "@/lib/api";

const STAGES = ["embed", "triage", "cleanup", "summarise", "analyse", "factcheck_judge", "feedback"];

/**
 * Smart-routing controls: mode switch, per-node health + quota, per-stage routes (pin / activate / priority),
 * and an OpenRouter catalog picker to add any model to any stage with provider options.
 */
export default function Models() {
  const me = useMe();
  const canEdit = me?.role === "data_admin" || me?.role === "owner";
  const qc = useQueryClient();
  const status = useQuery({ queryKey: qk.admin.llm, queryFn: api.admin.llmStatus, refetchInterval: 30_000 });
  const invalidate = () => qc.invalidateQueries({ queryKey: qk.admin.llm });

  const setMode = useMutation({ mutationFn: (m: RoutingMode) => api.admin.setMode(m), onSuccess: invalidate });
  const updateRoute = useMutation({
    mutationFn: (r: ModelRoute) => api.admin.updateRoute(r.id, toUpsert(r)),
    onSuccess: invalidate,
  });

  if (!status.data) return <p className="text-sm">{status.isError ? String(status.error) : "Loading…"}</p>;
  const s = status.data;

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Models & routing</h1>

      <section className="card flex flex-col gap-3 p-4">
        <h2 className="font-medium">Routing mode</h2>
        <div className="flex flex-wrap gap-2">
          {(Object.keys(ROUTING_MODES) as RoutingMode[]).map((m) => (
            <button
              key={m}
              className={`btn ${s.mode === m ? "btn-primary" : ""}`}
              disabled={!canEdit || setMode.isPending}
              onClick={() => setMode.mutate(m)}
              title={ROUTING_MODES[m].help}
            >
              {ROUTING_MODES[m].label}
            </button>
          ))}
        </div>
        <p className="text-sm text-[var(--color-ink-muted)]">{ROUTING_MODES[s.mode].help}</p>
        <p className="text-sm">
          Paid spend today: ${s.paid_spent_today_usd.toFixed(3)} of ${s.paid_cap_usd.toFixed(2)} cap
          {s.paid_cap_usd === 0 ? " (free routes only)" : ""}
        </p>
      </section>

      <section className="card p-4">
        <h2 className="mb-2 font-medium">Nodes</h2>
        <table className="w-full text-sm">
          <thead className="text-left text-[var(--color-ink-muted)]">
            <tr>
              <th className="p-1">Node</th>
              <th className="p-1">Kind</th>
              <th className="p-1">Health</th>
              <th className="p-1">Quota today</th>
              <th className="p-1">Latency p50</th>
              <th className="p-1">Private text</th>
              <th className="p-1">Heartbeat</th>
            </tr>
          </thead>
          <tbody>
            {s.nodes.map((n) => (
              <tr key={n.id} className="border-t border-[var(--color-line)]">
                <td className="p-1 font-mono">{n.id}</td>
                <td className="p-1">{n.kind}</td>
                <td className={`p-1 ${n.healthy ? "text-[var(--color-pos)]" : "text-[var(--color-neg)]"}`}>
                  {!n.enabled ? "disabled" : n.healthy ? "● up" : "● down"}
                </td>
                <td className="p-1">
                  {n.requests_today}
                  {n.daily_request_quota ? ` / ${n.daily_request_quota}` : " (unlimited)"}
                </td>
                <td className="p-1">{n.latency_p50_ms ? `${n.latency_p50_ms} ms` : "—"}</td>
                <td className="p-1">{n.privacy_ok ? "allowed" : "no"}</td>
                <td className="p-1 text-[var(--color-ink-muted)]">{n.last_heartbeat_at ? formatRelative(n.last_heartbeat_at) : "never"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {STAGES.map((stage) => {
        const routes = s.routes.filter((r) => r.stage === stage);
        if (routes.length === 0) return null;
        return (
          <section key={stage} className="card p-4">
            <h2 className="mb-2 font-medium">Stage: {stage}</h2>
            <table className="w-full text-sm">
              <thead className="text-left text-[var(--color-ink-muted)]">
                <tr>
                  <th className="p-1">Model</th>
                  <th className="p-1">Node</th>
                  <th className="p-1">Priority</th>
                  <th className="p-1">Quality</th>
                  <th className="p-1">Paid</th>
                  <th className="p-1">Pinned</th>
                  <th className="p-1">Active</th>
                </tr>
              </thead>
              <tbody>
                {routes.map((r) => (
                  <tr key={r.id} className="border-t border-[var(--color-line)]">
                    <td className="p-1 font-mono text-xs">{r.model}</td>
                    <td className="p-1">{r.node_id}</td>
                    <td className="p-1">
                      <input
                        className="btn w-20"
                        type="number"
                        defaultValue={r.priority}
                        disabled={!canEdit}
                        onBlur={(e) => Number(e.target.value) !== r.priority && updateRoute.mutate({ ...r, priority: Number(e.target.value) })}
                      />
                    </td>
                    <td className="p-1">{r.quality?.toFixed(2) ?? "—"}</td>
                    <td className="p-1">{r.is_paid ? "yes" : "free"}</td>
                    <td className="p-1">
                      <input type="checkbox" checked={r.pinned} disabled={!canEdit} onChange={(e) => updateRoute.mutate({ ...r, pinned: e.target.checked })} />
                    </td>
                    <td className="p-1">
                      <input type="checkbox" checked={r.active} disabled={!canEdit} onChange={(e) => updateRoute.mutate({ ...r, active: e.target.checked })} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        );
      })}

      {canEdit ? <AddRoute onAdded={invalidate} /> : <p className="text-xs text-[var(--color-ink-muted)]">Editing routes needs the data_admin role.</p>}
    </div>
  );
}

function toUpsert(r: ModelRoute): RouteUpsert {
  const { id: _id, quality: _q, ...rest } = r;
  return rest;
}

/** Search the live OpenRouter catalog and add a model to a stage with OpenRouter provider options. */
function AddRoute({ onAdded }: { onAdded: () => void }) {
  const [query, setQuery] = useState("");
  const [freeOnly, setFreeOnly] = useState(true);
  const [stage, setStage] = useState("analyse");
  const [model, setModel] = useState("");
  const [sort, setSort] = useState<"price" | "throughput" | "latency">("price");
  const [denyDataCollection, setDeny] = useState(false);
  const [noInt4, setNoInt4] = useState(true);
  const [priority, setPriority] = useState(50);

  const catalog = useQuery({
    queryKey: qk.admin.openrouter(query, freeOnly),
    queryFn: () => api.admin.openRouterModels(query || undefined, freeOnly),
    enabled: query.length >= 2 || freeOnly,
  });
  const selected = catalog.data?.find((m) => m.id === model);

  const add = useMutation({
    mutationFn: () =>
      api.admin.createRoute({
        stage,
        node_id: "openrouter",
        model,
        priority,
        is_paid: !selected?.is_free,
        context_window: selected?.context_length ?? null,
        pinned: false,
        active: true,
        params: {
          temperature: 0,
          provider: {
            sort,
            require_parameters: true,
            ...(denyDataCollection ? { data_collection: "deny" } : {}),
            ...(noInt4 ? { quantizations: ["fp8", "bf16", "fp16"] } : {}),
          },
        },
      }),
    onSuccess: () => {
      setModel("");
      onAdded();
    },
  });

  return (
    <section className="card flex flex-col gap-3 p-4">
      <h2 className="font-medium">Add an OpenRouter model</h2>
      <div className="flex flex-wrap gap-2 text-sm">
        <input className="btn flex-1" placeholder="Search models (e.g. llama, qwen, gemini)" value={query} onChange={(e) => setQuery(e.target.value)} />
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={freeOnly} onChange={(e) => setFreeOnly(e.target.checked)} /> Free only
        </label>
      </div>
      <div className="max-h-64 overflow-auto rounded-md border border-[var(--color-line)]">
        <table className="w-full text-xs">
          <tbody>
            {catalog.data?.slice(0, 200).map((m) => (
              <tr
                key={m.id}
                className={`cursor-pointer border-t border-[var(--color-line)] ${m.id === model ? "bg-[var(--color-surface-muted)]" : ""}`}
                onClick={() => setModel(m.id)}
              >
                <td className="p-1 font-mono">{m.id}</td>
                <td className="p-1">{m.is_free ? <span className="rounded border px-1">free</span> : `$${m.prompt_price_per_mtok?.toFixed(2)}/$${m.completion_price_per_mtok?.toFixed(2)} per 1M`}</td>
                <td className="p-1 text-right">{m.context_length?.toLocaleString("en-IN")} ctx</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <select className="btn" value={stage} onChange={(e) => setStage(e.target.value)}>
          {STAGES.filter((s) => s !== "embed").map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <label>
          Priority <input className="btn w-20" type="number" value={priority} onChange={(e) => setPriority(Number(e.target.value))} />
        </label>
        <select className="btn" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
          <option value="price">Provider sort: price (:floor)</option>
          <option value="throughput">Provider sort: throughput (:nitro)</option>
          <option value="latency">Provider sort: latency</option>
        </select>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={denyDataCollection} onChange={(e) => setDeny(e.target.checked)} /> Deny data collection
        </label>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={noInt4} onChange={(e) => setNoInt4(e.target.checked)} /> Exclude int4 providers
        </label>
        <button className="btn btn-primary" disabled={!model || add.isPending} onClick={() => add.mutate()}>
          Add {model ? <code>{model}</code> : "model"}
        </button>
      </div>
      {selected && !selected.is_free ? (
        <p className="text-xs text-[var(--color-warn)]">Paid model: only used while today's paid spend is under the cap (currently set on this page).</p>
      ) : null}
      {add.isError ? <p className="text-xs text-[var(--color-neg)]">{String(add.error)}</p> : null}
    </section>
  );
}
