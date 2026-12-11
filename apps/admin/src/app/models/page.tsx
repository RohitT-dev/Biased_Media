"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import type { LlmNodeStatus, ModelRoute, OllamaServerInfo, RouteUpsert, RoutingMode } from "@nazariya/api-client";
import { qk } from "@nazariya/api-client";
import { ROUTING_MODES, formatRelative } from "@nazariya/core";

import { useMe } from "@/components/AuthGate";
import { api } from "@/lib/api";

const STAGES = ["embed", "triage", "cleanup", "summarise", "analyse", "factcheck_judge", "feedback"];

/**
 * Smart-routing controls: mode switch, per-node health + quota, per-stage routes (pin / activate / priority),
 * Ollama servers on other PCs in the LAN (add / test / enable), a picker for the models installed on them,
 * an OpenRouter catalog picker to add any model to any stage with provider options, and a Claude model picker.
 */
export default function Models() {
  const me = useMe();
  const canEdit = me?.role === "data_admin" || me?.role === "owner";
  const qc = useQueryClient();
  const status = useQuery({ queryKey: qk.admin.llm, queryFn: api.admin.llmStatus, refetchInterval: 30_000 });
  const invalidate = () => qc.invalidateQueries({ queryKey: qk.admin.llm });

  const setMode = useMutation({ mutationFn: (m: RoutingMode) => api.admin.setMode(m), onSuccess: invalidate });
  const toggleNode = useMutation({
    mutationFn: (n: LlmNodeStatus) => api.admin.setNodeEnabled(n.id, !n.enabled),
    onSuccess: invalidate,
  });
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
        {canEdit ? <PaidCap mode={s.mode} cap={s.paid_cap_usd} onSaved={invalidate} /> : null}
      </section>

      <section className="card p-4">
        <h2 className="mb-2 font-medium">Nodes</h2>
        <table className="w-full text-sm">
          <thead className="text-left text-[var(--color-ink-muted)]">
            <tr>
              <th className="p-1">Node</th>
              <th className="p-1">Kind</th>
              <th className="p-1">Address</th>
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
                <td className="p-1 font-mono text-xs" title={n.notes ?? undefined}>
                  {n.effective_url}
                  {n.url_from_env ? <span className="ml-1 rounded border px-1 font-sans" title="OLLAMA_NODES in .env overrides the saved address">.env</span> : null}
                </td>
                <td className={`p-1 ${n.healthy ? "text-[var(--color-pos)]" : "text-[var(--color-neg)]"}`}>
                  {canEdit ? (
                    <label className="flex items-center gap-1" title="Enable / disable this node">
                      <input type="checkbox" checked={n.enabled} disabled={toggleNode.isPending} onChange={() => toggleNode.mutate(n)} />
                      {!n.enabled ? <span className="text-[var(--color-ink-muted)]">disabled</span> : n.healthy ? "● up" : "● down"}
                    </label>
                  ) : !n.enabled ? (
                    "disabled"
                  ) : n.healthy ? (
                    "● up"
                  ) : (
                    "● down"
                  )}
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

      {canEdit ? (
        <>
          <NetworkOllama nodes={s.nodes.filter((n) => n.kind === "ollama_local")} onSaved={invalidate} />
          <AddOllamaRoute nodes={s.nodes.filter((n) => n.kind === "ollama_local")} onAdded={invalidate} />
          <AddRoute onAdded={invalidate} />
          <AddClaudeRoute onAdded={invalidate} />
        </>
      ) : (
        <p className="text-xs text-[var(--color-ink-muted)]">Editing routes needs the data_admin role.</p>
      )}
    </div>
  );
}

/** Daily paid cap stored in the database. LLM_PAID_CAP_USD in .env is a hard ceiling on top of it. */
function PaidCap({ mode, cap, onSaved }: { mode: RoutingMode; cap: number; onSaved: () => void }) {
  const [value, setValue] = useState(String(cap));
  const save = useMutation({ mutationFn: () => api.admin.setMode(mode, Number(value)), onSuccess: onSaved });
  const valid = value !== "" && Number(value) >= 0;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <label>
        Daily paid cap (USD){" "}
        <input className="btn w-24" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} />
      </label>
      <button className="btn" disabled={!valid || Number(value) === cap || save.isPending} onClick={() => save.mutate()}>
        Save cap
      </button>
      <span className="text-xs text-[var(--color-ink-muted)]">LLM_PAID_CAP_USD in .env also applies; the lower value wins.</span>
      {save.isError ? <span className="text-xs text-[var(--color-neg)]">{String(save.error)}</span> : null}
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
        <p className="text-xs text-[var(--color-warn)]">Paid model: only used while today's paid spend is under the daily paid cap (set at the top of this page).</p>
      ) : null}
      {add.isError ? <p className="text-xs text-[var(--color-neg)]">{String(add.error)}</p> : null}
    </section>
  );
}

/**
 * Add a Claude model (Anthropic API) to a stage. Claude is always paid: the route only runs while today's paid
 * spend is under the cap, and its cost is computed from the per-token prices saved with the route.
 */
function AddClaudeRoute({ onAdded }: { onAdded: () => void }) {
  const [open, setOpen] = useState(false);
  const [stage, setStage] = useState("analyse");
  const [model, setModel] = useState("");
  const [priority, setPriority] = useState(60);
  const [priceIn, setPriceIn] = useState("");
  const [priceOut, setPriceOut] = useState("");
  const [maxTokens, setMaxTokens] = useState(8192);

  const catalog = useQuery({ queryKey: qk.admin.claude, queryFn: api.admin.claudeModels, enabled: open, retry: false });
  const selected = catalog.data?.find((m) => m.id === model);

  function pick(id: string) {
    setModel(id);
    const m = catalog.data?.find((x) => x.id === id);
    setPriceIn(m?.prompt_price_per_mtok != null ? String(m.prompt_price_per_mtok) : "");
    setPriceOut(m?.completion_price_per_mtok != null ? String(m.completion_price_per_mtok) : "");
  }

  const pricesOk = priceIn !== "" && priceOut !== "" && Number(priceIn) >= 0 && Number(priceOut) >= 0;
  const add = useMutation({
    mutationFn: () =>
      api.admin.createRoute({
        stage,
        node_id: "anthropic",
        model,
        priority,
        is_paid: true,
        context_window: selected?.context_length ?? null,
        pinned: false,
        active: true,
        params: {
          temperature: 0,
          max_tokens: maxTokens,
          price_in_per_mtok: Number(priceIn),
          price_out_per_mtok: Number(priceOut),
        },
      }),
    onSuccess: () => {
      setModel("");
      onAdded();
    },
  });

  if (!open) {
    return (
      <section className="card flex items-center justify-between gap-3 p-4">
        <h2 className="font-medium">Add a Claude model</h2>
        <button className="btn" onClick={() => setOpen(true)}>
          Show Claude models
        </button>
      </section>
    );
  }

  return (
    <section className="card flex flex-col gap-3 p-4">
      <h2 className="font-medium">Add a Claude model</h2>
      {catalog.isError ? <p className="text-sm text-[var(--color-neg)]">{String(catalog.error)}</p> : null}
      {catalog.isLoading ? <p className="text-sm">Loading…</p> : null}
      <div className="max-h-64 overflow-auto rounded-md border border-[var(--color-line)]">
        <table className="w-full text-xs">
          <tbody>
            {catalog.data?.map((m) => (
              <tr
                key={m.id}
                className={`cursor-pointer border-t border-[var(--color-line)] ${m.id === model ? "bg-[var(--color-surface-muted)]" : ""}`}
                onClick={() => pick(m.id)}
              >
                <td className="p-1 font-mono">{m.id}</td>
                <td className="p-1">{m.name}</td>
                <td className="p-1">
                  {m.prompt_price_per_mtok != null ? `$${m.prompt_price_per_mtok}/$${m.completion_price_per_mtok} per 1M` : "price: enter below"}
                </td>
                <td className="p-1 text-right">{m.context_length ? `${m.context_length.toLocaleString("en-IN")} ctx` : ""}</td>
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
        <label>
          Max output tokens{" "}
          <input className="btn w-24" type="number" value={maxTokens} onChange={(e) => setMaxTokens(Number(e.target.value))} />
        </label>
        <label>
          $ in / 1M <input className="btn w-20" inputMode="decimal" value={priceIn} onChange={(e) => setPriceIn(e.target.value)} />
        </label>
        <label>
          $ out / 1M <input className="btn w-20" inputMode="decimal" value={priceOut} onChange={(e) => setPriceOut(e.target.value)} />
        </label>
        <button className="btn btn-primary" disabled={!model || !pricesOk || add.isPending} onClick={() => add.mutate()}>
          Add {model ? <code>{model}</code> : "model"}
        </button>
      </div>
      <p className="text-xs text-[var(--color-warn)]">
        Claude is paid per token. It only runs while today&apos;s paid spend is under the cap — raise the cap here and
        LLM_PAID_CAP_USD in .env (the lower of the two applies). Prices are used to track that spend.
      </p>
      {add.isError ? <p className="text-xs text-[var(--color-neg)]">{String(add.error)}</p> : null}
    </section>
  );
}

function formatSize(bytes: number | null): string {
  if (!bytes) return "";
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`;
}

function OllamaModelList({ info }: { info: OllamaServerInfo }) {
  return (
    <div className="text-xs">
      <p className="text-[var(--color-pos)]">
        ● Connected to {info.base_url}
        {info.version ? ` (Ollama ${info.version})` : ""} in {info.latency_ms} ms — {info.models.length} model
        {info.models.length === 1 ? "" : "s"} installed
      </p>
      {info.models.length === 0 ? (
        <p className="text-[var(--color-warn)]">No models yet. On that PC run: ollama pull qwen3:4b &amp;&amp; ollama pull bge-m3</p>
      ) : (
        <p className="font-mono text-[var(--color-ink-muted)]">{info.models.map((m) => m.name).join(" · ")}</p>
      )}
    </div>
  );
}

/**
 * Ollama servers on other PCs in the LAN. Enter the PC's address, test it (lists its installed models), save.
 * The router and the workers pick up a saved node within ~30 s; local nodes may receive private text.
 */
function NetworkOllama({ nodes, onSaved }: { nodes: LlmNodeStatus[]; onSaved: () => void }) {
  const [id, setId] = useState("");
  const [address, setAddress] = useState("");
  const [privacyOk, setPrivacyOk] = useState(true);
  const [notes, setNotes] = useState("");

  const probe = useMutation({ mutationFn: () => api.admin.probeOllama(address) });
  const save = useMutation({
    mutationFn: () => api.admin.upsertOllamaNode({ id, address, privacy_ok: privacyOk, enabled: true, notes: notes || null }),
    onSuccess: () => {
      probe.reset();
      onSaved();
    },
  });

  function edit(n: LlmNodeStatus) {
    setId(n.id);
    setAddress(n.base_url.replace(/\/v1\/?$/, ""));
    setPrivacyOk(n.privacy_ok);
    setNotes(n.notes ?? "");
    probe.reset();
    save.reset();
  }

  const idOk = /^[a-z0-9][a-z0-9_-]{0,31}$/.test(id);
  const existing = nodes.find((n) => n.id === id);

  return (
    <section className="card flex flex-col gap-3 p-4">
      <h2 className="font-medium">Ollama on other PCs (network)</h2>
      <p className="text-sm text-[var(--color-ink-muted)]">
        Use a model running on another computer in your network. On that PC, start Ollama listening on the network
        (<code>OLLAMA_HOST=0.0.0.0</code>) and allow port 11434 in its firewall for your LAN only — Ollama has no
        password.
      </p>
      {nodes.length > 0 ? (
        <div className="flex flex-wrap gap-2 text-sm">
          <span className="text-[var(--color-ink-muted)]">Edit:</span>
          {nodes.map((n) => (
            <button key={n.id} className="btn" onClick={() => edit(n)} title={n.effective_url}>
              {n.id}
            </button>
          ))}
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label>
          Name <input className="btn w-32" placeholder="gpu-pc" value={id} onChange={(e) => setId(e.target.value.toLowerCase())} />
        </label>
        <label className="flex-1">
          Address{" "}
          <input
            className="btn w-full max-w-xs"
            placeholder="192.168.1.50 or 192.168.1.50:11434"
            value={address}
            onChange={(e) => {
              setAddress(e.target.value);
              probe.reset();
            }}
          />
        </label>
        <label className="flex items-center gap-1" title="Allow internal/admin text to be sent to this machine (yes for your own PCs)">
          <input type="checkbox" checked={privacyOk} onChange={(e) => setPrivacyOk(e.target.checked)} /> Private text OK
        </label>
        <label>
          Note <input className="btn w-48" placeholder="RTX PC in the study" value={notes} onChange={(e) => setNotes(e.target.value)} />
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <button className="btn" disabled={!address || probe.isPending} onClick={() => probe.mutate()}>
          {probe.isPending ? "Testing…" : "Test connection"}
        </button>
        <button className="btn btn-primary" disabled={!idOk || !address || save.isPending} onClick={() => save.mutate()}>
          {existing ? `Update ${id}` : "Save PC"}
        </button>
        {id && !idOk ? <span className="text-xs text-[var(--color-neg)]">Name: lowercase letters, digits, - and _</span> : null}
        {existing?.url_from_env ? (
          <span className="text-xs text-[var(--color-warn)]">OLLAMA_NODES in .env sets this node&apos;s address and wins over the saved one.</span>
        ) : null}
      </div>
      {probe.data ? <OllamaModelList info={probe.data} /> : null}
      {probe.isError ? <p className="text-xs text-[var(--color-neg)]">{String(probe.error)}</p> : null}
      {save.isSuccess ? <p className="text-xs text-[var(--color-pos)]">Saved. The workers use it within ~30 s; add its models to stages below.</p> : null}
      {save.isError ? <p className="text-xs text-[var(--color-neg)]">{String(save.error)}</p> : null}
    </section>
  );
}

/** Pick a model installed on an Ollama PC and add it to a stage (free; embeddings need an embedding model). */
function AddOllamaRoute({ nodes, onAdded }: { nodes: LlmNodeStatus[]; onAdded: () => void }) {
  const [nodeId, setNodeId] = useState("");
  const [stage, setStage] = useState("triage");
  const [model, setModel] = useState("");
  const [priority, setPriority] = useState(30);
  const [ctx, setCtx] = useState(8192);

  const enabled = nodes.filter((n) => n.enabled);
  const node = nodeId || enabled[0]?.id || "";
  const catalog = useQuery({
    queryKey: qk.admin.ollamaModels(node),
    queryFn: () => api.admin.nodeOllamaModels(node),
    enabled: !!node,
    retry: false,
  });
  const selected = catalog.data?.models.find((m) => m.name === model);

  const add = useMutation({
    mutationFn: () =>
      api.admin.createRoute({
        stage,
        node_id: node,
        model,
        priority,
        is_paid: false,
        context_window: ctx,
        pinned: false,
        active: true,
        params: stage === "embed" ? {} : { temperature: 0 },
      }),
    onSuccess: () => {
      setModel("");
      onAdded();
    },
  });

  if (enabled.length === 0) return null;
  const embedMismatch = !!selected && (stage === "embed") !== selected.is_embedding;

  return (
    <section className="card flex flex-col gap-3 p-4">
      <h2 className="font-medium">Add a model from an Ollama PC</h2>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <select
          className="btn"
          value={node}
          onChange={(e) => {
            setNodeId(e.target.value);
            setModel("");
          }}
        >
          {enabled.map((n) => (
            <option key={n.id} value={n.id}>
              {n.id} — {n.effective_url}
            </option>
          ))}
        </select>
        <button className="btn" onClick={() => catalog.refetch()} disabled={catalog.isFetching}>
          {catalog.isFetching ? "Loading…" : "Refresh"}
        </button>
      </div>
      {catalog.isError ? <p className="text-xs text-[var(--color-neg)]">{String(catalog.error)}</p> : null}
      {catalog.data ? (
        <div className="max-h-64 overflow-auto rounded-md border border-[var(--color-line)]">
          <table className="w-full text-xs">
            <tbody>
              {catalog.data.models.map((m) => (
                <tr
                  key={m.name}
                  className={`cursor-pointer border-t border-[var(--color-line)] ${m.name === model ? "bg-[var(--color-surface-muted)]" : ""}`}
                  onClick={() => {
                    setModel(m.name);
                    if (m.is_embedding) setStage("embed");
                    else if (stage === "embed") setStage("triage");
                  }}
                >
                  <td className="p-1 font-mono">{m.name}</td>
                  <td className="p-1">{m.is_embedding ? <span className="rounded border px-1">embedding</span> : m.family}</td>
                  <td className="p-1">{[m.parameter_size, m.quantization].filter(Boolean).join(" · ")}</td>
                  <td className="p-1 text-right">{formatSize(m.size_bytes)}</td>
                </tr>
              ))}
              {catalog.data.models.length === 0 ? (
                <tr>
                  <td className="p-2 text-[var(--color-warn)]">No models on this PC yet — run `ollama pull qwen3:4b` there.</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <select className="btn" value={stage} onChange={(e) => setStage(e.target.value)}>
          {STAGES.map((st) => (
            <option key={st}>{st}</option>
          ))}
        </select>
        <label>
          Priority <input className="btn w-20" type="number" value={priority} onChange={(e) => setPriority(Number(e.target.value))} />
        </label>
        <label>
          Context <input className="btn w-24" type="number" value={ctx} onChange={(e) => setCtx(Number(e.target.value))} />
        </label>
        <button className="btn btn-primary" disabled={!model || add.isPending} onClick={() => add.mutate()}>
          Add {model ? <code>{model}</code> : "model"}
        </button>
      </div>
      {embedMismatch ? (
        <p className="text-xs text-[var(--color-warn)]">
          {stage === "embed" ? "This doesn't look like an embedding model." : "Embedding models can only be used for the embed stage."}
        </p>
      ) : null}
      {add.isError ? <p className="text-xs text-[var(--color-neg)]">{String(add.error)}</p> : null}
    </section>
  );
}
