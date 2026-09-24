"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { qk } from "@nazariya/api-client";
import { formatRelative } from "@nazariya/core";

import { useMe } from "@/components/AuthGate";
import { api } from "@/lib/api";

/** Story curator: publish clusters once enough of their coverage is reviewed; write a neutral headline. */
export default function Stories() {
  const me = useMe();
  const qc = useQueryClient();
  const [status, setStatus] = useState<"open" | "published">("open");
  const [titles, setTitles] = useState<Record<string, string>>({});
  const q = useQuery({ queryKey: qk.admin.stories(status), queryFn: () => api.admin.stories(status) });
  const publish = useMutation({
    mutationFn: (v: { id: string; title?: string }) => api.admin.publishStory(v.id, v.title),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "stories"] }),
  });
  const canPublish = me?.role === "editor" || me?.role === "owner";

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Stories</h1>
        <div className="flex gap-2">
          {(["open", "published"] as const).map((s) => (
            <button key={s} className={`btn ${status === s ? "btn-primary" : ""}`} onClick={() => setStatus(s)}>
              {s}
            </button>
          ))}
        </div>
      </div>
      <table className="card w-full text-sm">
        <thead className="text-left text-[var(--color-ink-muted)]">
          <tr>
            <th className="p-2">Story</th>
            <th className="p-2">Outlets</th>
            <th className="p-2">Reviewed articles</th>
            <th className="p-2">Last seen</th>
            {status === "open" ? <th className="p-2">Publish</th> : null}
          </tr>
        </thead>
        <tbody>
          {q.data?.map((s) => (
            <tr key={s.id} className="border-t border-[var(--color-line)] align-top">
              <td className="p-2">
                <p>{s.title}</p>
                {status === "open" ? (
                  <input
                    className="btn mt-1 w-full"
                    placeholder="Neutral headline (optional)"
                    value={titles[s.id] ?? s.neutral_title ?? ""}
                    onChange={(e) => setTitles((t) => ({ ...t, [s.id]: e.target.value }))}
                  />
                ) : null}
              </td>
              <td className="p-2">{s.outlet_count}</td>
              <td className="p-2">{s.approved_articles}</td>
              <td className="p-2 text-[var(--color-ink-muted)]">{formatRelative(s.last_seen_at)}</td>
              {status === "open" ? (
                <td className="p-2">
                  <button
                    className="btn btn-primary"
                    disabled={!canPublish || s.approved_articles === 0 || publish.isPending}
                    title={s.approved_articles === 0 ? "Approve at least one article analysis first" : undefined}
                    onClick={() => publish.mutate({ id: s.id, title: titles[s.id] })}
                  >
                    Publish
                  </button>
                </td>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
      {!canPublish ? <p className="text-xs text-[var(--color-ink-muted)]">Publishing needs the editor role.</p> : null}
    </div>
  );
}
