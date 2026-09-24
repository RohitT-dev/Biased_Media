import type { Metadata } from "next";
import { notFound } from "next/navigation";

import type { StoryDetail } from "@nazariya/api-client";
import { PROPAGANDA_TECHNIQUES, VERDICTS, formatIST } from "@nazariya/core";

import { StanceBar } from "@/components/StanceBar";
import { VerdictBadge } from "@/components/VerdictBadge";
import { safe, serverApi } from "@/lib/api";
import { getT } from "@/lib/lang";

export const revalidate = 600;

async function load(id: string): Promise<StoryDetail | null> {
  return safe(serverApi(600).public.story(id), null);
}

export async function generateMetadata({ params }: { params: Promise<{ id: string }> }): Promise<Metadata> {
  const data = await load((await params).id);
  return data ? { title: data.story.title, description: data.story.summary ?? undefined } : { title: "Story not found" };
}

export default async function StoryPage({ params }: { params: Promise<{ id: string }> }) {
  const data = await load((await params).id);
  if (!data) notFound();
  const { lang, t } = await getT();

  // ClaimReview JSON-LD for every verdict we publish.
  const claimReviews = data.coverage.flatMap((c) =>
    c.claims.map((cl) => ({
      "@context": "https://schema.org",
      "@type": "ClaimReview",
      claimReviewed: cl.text,
      reviewRating: { "@type": "Rating", alternateName: VERDICTS[cl.verdict].en },
      itemReviewed: { "@type": "Claim", appearance: { "@type": "NewsArticle", url: c.url } },
    })),
  );

  return (
    <article className="flex flex-col gap-6">
      {claimReviews.length > 0 ? (
        <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(claimReviews) }} />
      ) : null}
      <header>
        <h1 className="text-2xl font-semibold leading-snug">{data.story.title}</h1>
        {data.story.summary ? <p className="mt-2 max-w-prose text-[var(--color-ink-muted)]">{data.story.summary}</p> : null}
        <p className="mt-2 text-xs text-[var(--color-ink-muted)]">
          {data.story.outlet_count} {t("story.outlets")} · {formatIST(data.story.first_seen_at, { dateStyle: "medium", timeStyle: "short" })}
        </p>
      </header>

      <h2 className="text-lg font-semibold">{t("story.coverage")}</h2>
      <div className="grid gap-4 md:grid-cols-2">
        {data.coverage.map((c) => (
          <section key={c.id} className="card flex flex-col gap-3 p-4">
            <div>
              <p className="text-xs uppercase tracking-wide text-[var(--color-ink-muted)]">{c.outlet_name ?? "Unknown outlet"}</p>
              <h3 className="font-medium leading-snug">{c.title}</h3>
              {c.published_at ? (
                <p className="text-xs text-[var(--color-ink-muted)]">{formatIST(c.published_at, { dateStyle: "medium", timeStyle: "short" })}</p>
              ) : null}
            </div>
            {c.summary ? <p className="text-sm">{c.summary}</p> : c.excerpt ? <p className="text-sm text-[var(--color-ink-muted)]">{c.excerpt}</p> : null}

            {c.stances.length > 0 ? (
              <div className="flex flex-col gap-2">
                <p className="text-xs font-medium text-[var(--color-ink-muted)]">{t("story.stanceToward")}</p>
                {c.stances.map((s) => (
                  <StanceBar key={s.party_slug} party={s.party_abbreviation ?? s.party_slug.toUpperCase()} score={s.score} reasoning={s.reasoning} lang={lang} />
                ))}
              </div>
            ) : null}

            {Object.keys(c.propaganda_techniques).length > 0 ? (
              <div>
                <p className="text-xs font-medium text-[var(--color-ink-muted)]">{t("story.techniques")}</p>
                <ul className="mt-1 flex flex-wrap gap-1">
                  {Object.entries(c.propaganda_techniques).map(([tech, n]) => (
                    <li key={tech} title={PROPAGANDA_TECHNIQUES[tech]?.description} className="rounded-full border border-[var(--color-line)] px-2 py-0.5 text-xs">
                      {(lang === "hi" ? PROPAGANDA_TECHNIQUES[tech]?.hi : PROPAGANDA_TECHNIQUES[tech]?.en) ?? tech} × {n}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {c.claims.length > 0 ? (
              <div className="flex flex-col gap-2">
                <p className="text-xs font-medium text-[var(--color-ink-muted)]">{t("story.claims")}</p>
                {c.claims.map((cl) => (
                  <div key={cl.id} className="text-sm">
                    <VerdictBadge verdict={cl.verdict} lang={lang} /> <span>{cl.text}</span>
                    {cl.verdict_explanation ? <p className="mt-1 text-xs text-[var(--color-ink-muted)]">{cl.verdict_explanation}</p> : null}
                  </div>
                ))}
              </div>
            ) : null}

            <a href={c.url} target="_blank" rel="noreferrer" className="mt-auto text-sm underline">
              {t("story.readOriginal")} ↗
            </a>
          </section>
        ))}
      </div>
      <p className="text-xs text-[var(--color-ink-muted)]">{t("trust.aiAssisted")}</p>
    </article>
  );
}
