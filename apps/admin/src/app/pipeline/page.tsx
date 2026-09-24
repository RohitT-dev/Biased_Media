"use client";

import { useQuery } from "@tanstack/react-query";

import { qk } from "@nazariya/api-client";
import { formatRelative } from "@nazariya/core";

import { api } from "@/lib/api";

export default function Pipeline() {
  const q = useQuery({ queryKey: qk.admin.health, queryFn: api.admin.pipelineHealth, refetchInterval: 30_000 });
  if (!q.data) return <p className="text-sm">{q.isError ? String(q.error) : "Loading…"}</p>;
  const h = q.data;
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Pipeline health</h1>
      <div className="grid gap-4 md:grid-cols-3">
        <Counts title="Articles by status" data={h.articles_by_status} />
        <Counts title="Jobs by queue" data={h.jobs_by_queue_status} />
        <Counts title="LLM calls today" data={h.llm_calls_today} />
      </div>
      <section className="card p-4">
        <h2 className="mb-2 font-medium">Stats loaders</h2>
        {h.loader_runs.length === 0 ? (
          <p className="text-sm text-[var(--color-ink-muted)]">No loader has run yet. Try `nazariya load all`.</p>
        ) : null}
        <table className="w-full text-sm">
          <tbody>
            {h.loader_runs.map((r) => (
              <tr key={r.loader} className="border-t border-[var(--color-line)] align-top">
                <td className="p-1 font-mono text-xs">{r.loader}</td>
                <td className={`p-1 ${r.ok ? "text-[var(--color-pos)]" : r.ok === false ? "text-[var(--color-neg)]" : ""}`}>
                  {r.ok === null ? "running" : r.ok ? "ok" : "failed"}
                </td>
                <td className="p-1">{r.rows_written ?? 0} rows</td>
                <td className="p-1 text-xs text-[var(--color-ink-muted)]">
                  {r.message}
                  {r.unmatched.length > 0 ? (
                    <span className="block text-[var(--color-warn)]">
                      Unmatched names ({r.unmatched.length}): {r.unmatched.slice(0, 8).join(", ")}
                      {r.unmatched.length > 8 ? "…" : ""} — add them as geo aliases.
                    </span>
                  ) : null}
                </td>
                <td className="p-1 text-xs">{formatRelative(r.started_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section className="card p-4">
        <h2 className="mb-2 font-medium">Feeds needing attention</h2>
        {h.failing_feeds.length === 0 ? <p className="text-sm text-[var(--color-ink-muted)]">All feeds healthy.</p> : null}
        <table className="w-full text-sm">
          <tbody>
            {h.failing_feeds.map((f) => (
              <tr key={f.url} className="border-t border-[var(--color-line)]">
                <td className="p-1 font-mono text-xs">{f.url}</td>
                <td className="p-1">{f.consecutive_failures} failures</td>
                <td className="p-1 text-xs text-[var(--color-ink-muted)]">{f.last_error ?? "not verified yet"}</td>
                <td className="p-1 text-xs">{f.last_ok_at ? `ok ${formatRelative(f.last_ok_at)}` : "never ok"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

function Counts({ title, data }: { title: string; data: Record<string, number> }) {
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1]);
  return (
    <section className="card p-4">
      <h2 className="mb-2 font-medium">{title}</h2>
      {entries.length === 0 ? <p className="text-sm text-[var(--color-ink-muted)]">No data yet.</p> : null}
      <ul className="text-sm">
        {entries.map(([k, v]) => (
          <li key={k} className="flex justify-between border-t border-[var(--color-line)] py-1">
            <span className="font-mono text-xs">{k}</span>
            <span>{v.toLocaleString("en-IN")}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
