import type { Metadata } from "next";

export const metadata: Metadata = { title: "How we work" };

export default function Methodology() {
  return (
    <article className="prose max-w-prose">
      <h1 className="text-2xl font-semibold">How we work</h1>
      <ol className="mt-4 flex list-decimal flex-col gap-3 pl-5">
        <li>
          <strong>Collect.</strong> We read public RSS feeds and pages of outlets across the political spectrum, plus
          government press releases, respecting each site's robots.txt. We show headlines, short excerpts and links — never
          full articles.
        </li>
        <li>
          <strong>Analyse.</strong> AI models identify the parties an article discusses, its stance toward each (from very
          critical to very favourable), persuasion techniques from a published research taxonomy (SemEval-2020), and
          checkable claims. Every label points to the exact sentences it is based on.
        </li>
        <li>
          <strong>Review.</strong> Nothing is published until a human editor approves it. Editors can change any score and
          reject any label. We record which model produced each analysis.
        </li>
        <li>
          <strong>Fact-check.</strong> Claims are checked against existing fact-checks, official statistics and the text of
          the Constitution and Acts. If we can't find evidence, the verdict is <em>Unverifiable</em>.
        </li>
        <li>
          <strong>Local data.</strong> Numbers come from NCRB, MoSPI, Jal Jeevan Mission, PMGSY and other public sources. Data
          published by a government about its own work is labelled <em>Govt-reported</em>. Every number links to its source.
        </li>
        <li>
          <strong>Same rules for everyone.</strong> We apply the same rubric to every party, and test our models by swapping
          party names to catch lopsided scoring.
        </li>
      </ol>
      <p className="mt-6 text-sm text-[var(--color-ink-muted)]">
        Found a mistake? Every page has a correction log; corrections are published, not silently edited.
      </p>
    </article>
  );
}
