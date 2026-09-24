import type { Scorecard as ScorecardT } from "@nazariya/api-client";
import { comparisonLabel, formatINR, formatMetric } from "@nazariya/core";
import { translator, type Lang } from "@nazariya/i18n";

import { SourceChip } from "./SourceChip";
import { StoryCard } from "./StoryCard";

const compClass = {
  better: "text-[var(--color-pos)]",
  worse: "text-[var(--color-neg)]",
  similar: "text-[var(--color-ink-muted)]",
  "n/a": "text-[var(--color-ink-muted)]",
} as const;

/** Presentational scorecard used by the AC/district page and the map side panel. */
export function Scorecard({ data, lang = "en", compact = false }: { data: ScorecardT; lang?: Lang; compact?: boolean }) {
  const t = translator(lang);
  const name = lang === "hi" && data.unit.name_hi ? data.unit.name_hi : data.unit.name_en;
  return (
    <div className="flex flex-col gap-5">
      <div>
        <p className="text-xs uppercase tracking-wide text-[var(--color-ink-muted)]">{data.unit.level === "ac" ? "Assembly constituency" : data.unit.level}</p>
        <h2 className="text-xl font-semibold">{name}</h2>
      </div>

      <section className="grid gap-3 sm:grid-cols-2">
        {data.metrics.length === 0 ? <p className="text-sm text-[var(--color-ink-muted)]">{t("map.noData")}</p> : null}
        {data.metrics.map((m) => (
          <div key={m.metric.key} className="card p-3">
            <p className="text-sm text-[var(--color-ink-muted)]">{lang === "hi" && m.metric.name_hi ? m.metric.name_hi : m.metric.name_en}</p>
            <p className="text-2xl font-semibold">{formatMetric(m.value, m.metric.unit)}</p>
            <p className={`text-sm ${compClass[m.comparison]}`}>
              {comparisonLabel(m.comparison, lang)}
              {m.state_average !== null ? ` (${formatMetric(m.state_average, m.metric.unit)})` : ""}
            </p>
            {m.national_average !== null ? (
              <p className="text-xs text-[var(--color-ink-muted)]">
                {lang === "hi" ? "भारत" : "India"}: {formatMetric(m.national_average, m.metric.unit)}
              </p>
            ) : null}
            <SourceChip
              source={m.metric.source}
              url={m.metric.source_url}
              period={m.period}
              govtReported={m.metric.govt_reported}
              govtLabel={t("scorecard.govtReported")}
            />
          </div>
        ))}
      </section>

      {data.representatives.length > 0 ? (
        <section>
          <h3 className="mb-2 font-medium">{t("scorecard.representatives")}</h3>
          <ul className="flex flex-col gap-2">
            {data.representatives.map((r) => (
              <li key={`${r.name_en}-${r.house}`} className="card p-3 text-sm">
                <p className="font-medium">
                  {lang === "hi" && r.name_hi ? r.name_hi : r.name_en}{" "}
                  <span className="text-[var(--color-ink-muted)]">· {r.party_abbreviation ?? r.party ?? "Independent"}</span>
                </p>
                <p className="text-[var(--color-ink-muted)]">
                  {r.criminal_cases !== null ? `Declared criminal cases: ${r.criminal_cases}` : null}
                  {r.assets_inr !== null ? ` · Declared assets: ${formatINR(r.assets_inr, lang)}` : null}
                  {r.affidavit_url ? (
                    <>
                      {" · "}
                      <a href={r.affidavit_url} target="_blank" rel="noreferrer" className="underline">
                        affidavit
                      </a>
                    </>
                  ) : null}
                </p>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {!compact || data.stories.length > 0 ? (
        <section>
          <h3 className="mb-2 font-medium">{t("scorecard.stories")}</h3>
          <div className="flex flex-col gap-2">
            {data.stories.slice(0, compact ? 3 : 10).map((s) => (
              <StoryCard key={s.id} story={s} lang={lang} />
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}
