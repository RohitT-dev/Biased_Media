import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { MapView } from "@/components/MapView";
import { getLang } from "@/lib/lang";

const SUPPORTED = new Set(["up"]);

export async function generateMetadata({ params }: { params: Promise<{ state: string }> }): Promise<Metadata> {
  const { state } = await params;
  return {
    title: state === "up" ? "Uttar Pradesh — god's-eye view" : state.toUpperCase(),
    description: "Crime, roads, schemes and news coverage for every district and constituency, with sources.",
  };
}

export default async function StatePage({ params }: { params: Promise<{ state: string }> }) {
  const { state } = await params;
  if (!SUPPORTED.has(state)) notFound();
  const lang = await getLang();
  return (
    <div className="flex flex-col gap-3">
      <h1 className="text-xl font-semibold">{lang === "hi" ? "उत्तर प्रदेश" : "Uttar Pradesh"}</h1>
      <Suspense fallback={<div className="card h-[70dvh] animate-pulse" />}>
        <MapView state={state.toUpperCase()} lang={lang} />
      </Suspense>
    </div>
  );
}
