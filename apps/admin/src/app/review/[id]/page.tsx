"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import type { AdminSpan, AnalysisDetail, Verdict } from "@nazariya/api-client";
import { qk } from "@nazariya/api-client";
import { PROPAGANDA_TECHNIQUES, VERDICTS, stanceLabel } from "@nazariya/core";

import { api } from "@/lib/api";

/**
 * Review one AI analysis: article text with highlighted propaganda spans, stance sliders pre-filled by the model,
 * claims with verdict pickers, other model runs side by side, and "Re-run with…" any model.
 * Shortcuts: A = approve, R = reject.
 */
export default function ReviewPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: qk.admin.analysis(id), queryFn: () => api.admin.analysis(id) });

  const [scores, setScores] = useState<Record<string, number>>({});
  const [spanDecisions, setSpanDecisions] = useState<Record<string, boolean>>({});
  const [note, setNote] = useState("");

  useEffect(() => {
    if (!q.data) return;
    setScores(Object.fromEntries(q.data.stances.map((s) => [s.party_id, s.score])));
    setSpanDecisions(Object.fromEntries(q.data.spans.map((s) => [s.id, s.accepted ?? true])));
  }, [q.data]);

  const review = useMutation({
    mutationFn: (action: "approve" | "reject") =>
      api.admin.review(id, {
        action,
        note: note || null,
        stances: Object.entries(scores).map(([party_id, score]) => ({ party_id, score })),
        spans: Object.entries(spanDecisions).map(([span_id, accepted]) => ({ span_id, accepted })),
      }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["admin", "queue"] });
      router.push("/");
    },
  });

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.target as HTMLElement).closest("input, textarea, select")) return;
      if (e.key === "a") review.mutate("approve");
      if (e.key === "r") review.mutate("reject");
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [review]);

  if (q.isLoading) return <p className="text-sm">Loading…</p>;
  if (!q.data) return <p className="text-sm text-[var(--color-neg)]">{String(q.error ?? "Not found")}</p>;
  const d = q.data;

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_420px]">
      <section className="flex flex-col gap-3">
        <Link href="/" className="text-sm underline">
          ← Queue
        </Link>
        <h1 className="text-xl font-semibold">{d.article.title}</h1>
        <p className="text-sm text-[var(--color-ink-muted)]">
          {d.article.outlet} ·{" "}
          <a className="underline" href={d.article.url} target="_blank" rel="noreferrer">
            original ↗
          </a>{" "}
          · model <code>{d.analysis.model}</code> @ {d.analysis.node_id} · confidence {d.analysis.confidence?.toFixed(2) ?? "—"}
        </p>
        <ArticleText body={d.article.body ?? ""} spans={d.spans} decisions={spanDecisions} />
      </section>

      <aside className="flex flex-col gap-5">
        <div className="card flex flex-col gap-3 p-4">
          <h2 className="font-medium">Stance per party</h2>
          {d.stances.length === 0 ? <p className="text-sm text-[var(--color-ink-muted)]">No parties detected.</p> : null}
          {d.stances.map((s) => (
            <div key={s.party_id} className="flex flex-col gap-1 text-sm">
              <div className="flex items-center justify-between">
                <span className="font-medium">{s.abbreviation ?? s.slug}</span>
                <span className="text-[var(--color-ink-muted)]">
                  {stanceLabel(scores[s.party_id] ?? s.score)}
                  {scores[s.party_id] !== undefined && scores[s.party_id] !== s.score ? " (edited)" : ""}
                </span>
              </div>
              <input
                type="range"
                min={-2}
                max={2}
                step={1}
                value={scores[s.party_id] ?? s.score}
                onChange={(e) => setScores((prev) => ({ ...prev, [s.party_id]: Number(e.target.value) }))}
                aria-label={`Stance toward ${s.abbreviation ?? s.slug}`}
              />
              <p className="text-xs text-[var(--color-ink-muted)]">{s.reasoning}</p>
            </div>
          ))}
        </div>

        <div className="card flex flex-col gap-2 p-4">
          <h2 className="font-medium">Propaganda spans</h2>
          {d.spans.length === 0 ? <p className="text-sm text-[var(--color-ink-muted)]">None flagged.</p> : null}
          {d.spans.map((s) => (
            <label key={s.id} className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                checked={spanDecisions[s.id] ?? true}
                onChange={(e) => setSpanDecisions((prev) => ({ ...prev, [s.id]: e.target.checked }))}
              />
              <span>
                <strong>{PROPAGANDA_TECHNIQUES[s.technique]?.en ?? s.technique}</strong>: “{s.quote}”
                {s.explanation ? <span className="block text-xs text-[var(--color-ink-muted)]">{s.explanation}</span> : null}
              </span>
            </label>
          ))}
        </div>

        <Claims claims={d.claims} />
        <Alternatives detail={d} />

        <div className="card flex flex-col gap-2 p-4">
          <textarea className="btn min-h-16" placeholder="Review note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="flex gap-2">
            <button className="btn btn-primary flex-1" disabled={review.isPending} onClick={() => review.mutate("approve")}>
              Approve (A)
            </button>
            <button className="btn flex-1" disabled={review.isPending} onClick={() => review.mutate("reject")}>
              Reject (R)
            </button>
          </div>
          {review.isError ? <p className="text-sm text-[var(--color-neg)]">{String(review.error)}</p> : null}
        </div>
      </aside>
    </div>
  );
}

function ArticleText({ body, spans, decisions }: { body: string; spans: AdminSpan[]; decisions: Record<string, boolean> }) {
  const parts = useMemo(() => {
    const sorted = [...spans].sort((a, b) => a.start_char - b.start_char);
    const out: { text: string; span?: AdminSpan }[] = [];
    let pos = 0;
    for (const s of sorted) {
      if (s.start_char < pos) continue; // overlapping span — skip in the highlight view
      out.push({ text: body.slice(pos, s.start_char) });
      out.push({ text: body.slice(s.start_char, s.end_char), span: s });
      pos = s.end_char;
    }
    out.push({ text: body.slice(pos) });
    return out;
  }, [body, spans]);

  return (
    <div className="card whitespace-pre-wrap p-4 leading-relaxed">
      {parts.map((p, i) =>
        p.span ? (
          <mark
            key={i}
            data-technique={p.span.technique}
            data-rejected={decisions[p.span.id] === false}
            title={PROPAGANDA_TECHNIQUES[p.span.technique]?.en ?? p.span.technique}
          >
            {p.text}
          </mark>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </div>
  );
}

function Claims({ claims }: { claims: AnalysisDetail["claims"] }) {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: ["admin", "analysis"] });
  const update = useMutation({
    mutationFn: (v: { id: string; verdict: Verdict | null; status: string }) =>
      api.admin.updateClaim(v.id, { verdict: v.verdict, status: v.status }),
    onSuccess: refresh,
  });
  const run = useMutation({ mutationFn: (id: string) => api.admin.runFactcheck(id), onSuccess: refresh });
  const decide = useMutation({
    mutationFn: (v: { id: string; approve: boolean; verdict?: Verdict | null }) =>
      api.admin.decideClaim(v.id, { approve: v.approve, verdict: v.verdict ?? null }),
    onSuccess: refresh,
  });
  const [overrides, setOverrides] = useState<Record<string, Verdict | "">>({});

  return (
    <div className="card flex flex-col gap-4 p-4">
      <h2 className="font-medium">Claims &amp; fact-checks</h2>
      {claims.length === 0 ? <p className="text-sm text-[var(--color-ink-muted)]">No check-worthy claims.</p> : null}
      {claims.map((c) => (
        <div key={c.id} className="flex flex-col gap-2 border-t border-[var(--color-line)] pt-3 text-sm first:border-t-0 first:pt-0">
          <p>
            {c.text}{" "}
            <span className="text-xs text-[var(--color-ink-muted)]">
              ({c.type}, check-worthiness {c.checkworthiness?.toFixed(2) ?? "—"}) · fact-check: {c.factcheck_status}
            </span>
          </p>

          {c.suggested_verdict ? (
            <div className="rounded-md bg-[var(--color-surface-muted)] p-2">
              <p>
                <strong>Agent suggests: {VERDICTS[c.suggested_verdict].en}</strong>
                <span className="text-xs text-[var(--color-ink-muted)]"> (confidence {c.suggested_confidence?.toFixed(2) ?? "—"})</span>
              </p>
              {c.suggested_explanation ? <p className="mt-1">{c.suggested_explanation}</p> : null}
            </div>
          ) : null}

          {c.evidence.length > 0 ? (
            <ol className="flex flex-col gap-1 text-xs">
              {c.evidence.map((e) => (
                <li key={`${c.id}-${e.position}`}>
                  <span className="font-mono">[{e.position}]</span> <span className="rounded border px-1">{e.kind}</span>{" "}
                  {e.source_url ? (
                    <a className="underline" href={e.source_url} target="_blank" rel="noreferrer">
                      {e.title}
                    </a>
                  ) : (
                    e.title
                  )}
                  {e.rating ? <span className="text-[var(--color-warn)]"> — {e.rating}</span> : null}
                  {e.snippet ? <span className="block text-[var(--color-ink-muted)]">{e.snippet.slice(0, 280)}</span> : null}
                </li>
              ))}
            </ol>
          ) : null}

          {c.factcheck_error ? <p className="text-xs text-[var(--color-neg)]">Agent error: {c.factcheck_error}</p> : null}

          <div className="flex flex-wrap items-center gap-2">
            {c.factcheck_status === "awaiting_review" ? (
              <>
                <button className="btn btn-primary" disabled={decide.isPending} onClick={() => decide.mutate({ id: c.id, approve: true })}>
                  Accept suggestion
                </button>
                <select
                  className="btn"
                  value={overrides[c.id] ?? ""}
                  onChange={(e) => setOverrides((o) => ({ ...o, [c.id]: e.target.value as Verdict | "" }))}
                >
                  <option value="">Override verdict…</option>
                  {(Object.keys(VERDICTS) as Verdict[]).map((v) => (
                    <option key={v} value={v}>
                      {VERDICTS[v].en}
                    </option>
                  ))}
                </select>
                <button
                  className="btn"
                  disabled={!overrides[c.id] || decide.isPending}
                  onClick={() => decide.mutate({ id: c.id, approve: true, verdict: overrides[c.id] as Verdict })}
                >
                  Publish override
                </button>
                <button className="btn" disabled={decide.isPending} onClick={() => decide.mutate({ id: c.id, approve: false })}>
                  Reject claim
                </button>
              </>
            ) : (
              <>
                <button
                  className="btn"
                  disabled={run.isPending || c.factcheck_status === "queued" || c.factcheck_status === "running"}
                  onClick={() => run.mutate(c.id)}
                >
                  {c.factcheck_status === "none" || c.factcheck_status === "failed" ? "Run fact-check" : "Re-run fact-check"}
                </button>
                <select
                  className="btn"
                  value={c.verdict ?? ""}
                  onChange={(e) => update.mutate({ id: c.id, verdict: (e.target.value || null) as Verdict | null, status: c.status })}
                >
                  <option value="">Manual verdict…</option>
                  {(Object.keys(VERDICTS) as Verdict[]).map((v) => (
                    <option key={v} value={v}>
                      {VERDICTS[v].en}
                    </option>
                  ))}
                </select>
                <button
                  className="btn"
                  disabled={!c.verdict || c.status === "approved"}
                  onClick={() => update.mutate({ id: c.id, verdict: c.verdict, status: "approved" })}
                >
                  {c.status === "approved" ? "Published" : "Publish"}
                </button>
              </>
            )}
          </div>
        </div>
      ))}
      {run.isError || decide.isError ? (
        <p className="text-xs text-[var(--color-neg)]">{String(run.error ?? decide.error)}</p>
      ) : null}
    </div>
  );
}

/** Other model runs for this article + on-demand "Re-run with…" (smart switching override). */
function Alternatives({ detail }: { detail: AnalysisDetail }) {
  const [model, setModel] = useState("");
  const llm = useQuery({ queryKey: qk.admin.llm, queryFn: api.admin.llmStatus });
  const analyseModels = useMemo(
    () => Array.from(new Set((llm.data?.routes ?? []).filter((r) => r.stage === "analyse" && r.active).map((r) => r.model))),
    [llm.data],
  );
  const run = useMutation({ mutationFn: (models: string[]) => api.admin.run(detail.article.id, models) });

  return (
    <div className="card flex flex-col gap-2 p-4 text-sm">
      <h2 className="font-medium">Other model runs</h2>
      {detail.alternatives.length === 0 ? <p className="text-[var(--color-ink-muted)]">None yet.</p> : null}
      {detail.alternatives.map((a) => (
        <p key={a.id}>
          {a.stage === "analyse" ? (
            <Link className="underline" href={`/review/${a.id}`}>
              {a.model}
            </Link>
          ) : (
            <span>{a.model}</span>
          )}{" "}
          <span className="text-[var(--color-ink-muted)]">
            · {a.stage} · {a.status} · conf {a.confidence?.toFixed(2) ?? "—"}
          </span>
          {a.summary ? <span className="block text-xs text-[var(--color-ink-muted)]">{a.summary}</span> : null}
        </p>
      ))}
      <div className="mt-2 flex gap-2">
        <select className="btn flex-1" value={model} onChange={(e) => setModel(e.target.value)}>
          <option value="">Smart router picks</option>
          {analyseModels.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>
        <button className="btn" disabled={run.isPending} onClick={() => run.mutate(model ? [model] : [])}>
          Re-run with…
        </button>
      </div>
      <button className="btn" disabled={run.isPending || analyseModels.length < 2} onClick={() => run.mutate(analyseModels.slice(0, 3))}>
        Compare top 3 models
      </button>
      {run.isSuccess ? <p className="text-xs text-[var(--color-pos)]">Queued {run.data?.queued ?? 0} run(s). Results appear here as drafts.</p> : null}
    </div>
  );
}
