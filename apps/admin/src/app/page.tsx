"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { qk } from "@nazariya/api-client";
import { formatRelative } from "@nazariya/core";

import { api } from "@/lib/api";

/** Review queue: lowest-confidence items first, so reviewer time goes where models are least sure. */
export default function ReviewQueue() {
  const [lowOnly, setLowOnly] = useState(false);
  const maxConfidence = lowOnly ? 0.6 : undefined;
  const q = useQuery({
    queryKey: qk.admin.queue(maxConfidence),
    queryFn: () => api.admin.reviewQueue(50, maxConfidence),
    refetchInterval: 30_000,
  });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Review queue</h1>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} />
          Low confidence only (≤ 0.6)
        </label>
      </div>
      {q.isLoading ? <p className="text-sm">Loading…</p> : null}
      {q.isError ? <p className="text-sm text-[var(--color-neg)]">{String(q.error)}</p> : null}
      {q.data?.length === 0 ? <p className="text-sm text-[var(--color-ink-muted)]">Nothing to review.</p> : null}
      <table className="card w-full text-sm">
        <thead className="text-left text-[var(--color-ink-muted)]">
          <tr>
            <th className="p-2">Article</th>
            <th className="p-2">Outlet</th>
            <th className="p-2">Model</th>
            <th className="p-2">Confidence</th>
            <th className="p-2">Age</th>
          </tr>
        </thead>
        <tbody>
          {q.data?.map((item) => (
            <tr key={item.analysis_id} className="border-t border-[var(--color-line)]">
              <td className="p-2">
                <Link className="underline" href={`/review/${item.analysis_id}`}>
                  {item.title ?? "(untitled)"}
                </Link>
                {item.escalated ? <span className="ml-2 rounded border px-1 text-xs">escalated</span> : null}
              </td>
              <td className="p-2">{item.outlet}</td>
              <td className="p-2 font-mono text-xs">
                {item.model}
                <span className="text-[var(--color-ink-muted)]"> @ {item.node_id}</span>
              </td>
              <td className="p-2">{item.confidence?.toFixed(2) ?? "—"}</td>
              <td className="p-2 text-[var(--color-ink-muted)]">{formatRelative(item.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
