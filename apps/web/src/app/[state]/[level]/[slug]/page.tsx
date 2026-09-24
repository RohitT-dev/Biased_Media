import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AlertButton } from "@/components/AlertButton";
import { Scorecard } from "@/components/Scorecard";
import { safe, serverApi } from "@/lib/api";
import { getLang } from "@/lib/lang";

export const revalidate = 3600;
export const dynamicParams = true;

type Params = { state: string; level: string; slug: string };

/** Pre-render every district + AC page at build when the API is reachable; otherwise render on first request. */
export async function generateStaticParams(): Promise<Params[]> {
  const api = serverApi(3600);
  const out: Params[] = [];
  for (const level of ["district", "ac"] as const) {
    const units = await safe(api.public.units("UP", level), []);
    out.push(...units.map((u) => ({ state: "up", level, slug: u.slug })));
  }
  return out;
}

async function findUnit(p: Params) {
  if (p.level !== "district" && p.level !== "ac") return null;
  const units = await safe(serverApi(86400).public.units(p.state.toUpperCase(), p.level), []);
  return units.find((u) => u.slug === p.slug) ?? null;
}

export async function generateMetadata({ params }: { params: Promise<Params> }): Promise<Metadata> {
  const unit = await findUnit(await params);
  if (!unit) return { title: "Not found" };
  const kind = unit.level === "ac" ? "constituency" : "district";
  return {
    title: `${unit.name_en} ${kind} — record & news coverage`,
    description: `Crime, roads, schemes, elected representatives and how the news about ${unit.name_en} is covered.`,
  };
}

export default async function UnitPage({ params }: { params: Promise<Params> }) {
  const p = await params;
  const unit = await findUnit(p);
  if (!unit) notFound();
  const lang = await getLang();
  const data = await safe(serverApi(3600).public.scorecard(unit.id), null);
  if (!data) {
    return <p className="text-[var(--color-ink-muted)]">This page is temporarily unavailable. Please try again shortly.</p>;
  }
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "Place",
    name: unit.name_en,
    alternateName: unit.name_hi ?? undefined,
    containedInPlace: { "@type": "State", name: "Uttar Pradesh" },
  };
  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }} />
      <div className="mb-4 flex justify-end">
        <AlertButton
          topic={`${unit.level}:${unit.code}`}
          areaName={lang === "hi" && unit.name_hi ? unit.name_hi : unit.name_en}
          lang={lang}
        />
      </div>
      <Scorecard data={data} lang={lang} />
    </>
  );
}
