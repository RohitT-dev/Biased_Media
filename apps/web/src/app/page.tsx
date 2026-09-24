import Link from "next/link";

import { LocateButton } from "@/components/LocateButton";
import { StoryCard } from "@/components/StoryCard";
import { safe, serverApi } from "@/lib/api";
import { getT } from "@/lib/lang";

export const revalidate = 300;

export default async function Home() {
  const { lang, t } = await getT();
  const api = serverApi(300);
  const [stories, districts] = await Promise.all([
    safe(api.public.stories("UP"), { items: [], next_cursor: null }),
    safe(api.public.units("UP", "district"), []),
  ]);

  return (
    <div className="flex flex-col gap-8">
      <section className="card flex flex-col gap-4 p-5 md:flex-row md:items-end md:justify-between">
        <div>
          <h1 className="text-2xl font-semibold">{t("home.pickArea")}</h1>
          <p className="mt-1 max-w-prose text-[var(--color-ink-muted)]">
            {lang === "hi"
              ? "अपने विधानसभा क्षेत्र का रिकॉर्ड देखें, और जानें कि ख़बरें किसने कैसे दिखाईं।"
              : "See your constituency's record, and how each outlet covered the news about it."}
          </p>
        </div>
        <div className="flex flex-col gap-2 md:items-end">
          <LocateButton label={t("home.useLocation")} note={t("home.locationNote")} />
          <Link href="/up" className="text-sm underline">
            {lang === "hi" ? "या उत्तर प्रदेश का नक्शा खोलें" : "or open the Uttar Pradesh map"} →
          </Link>
        </div>
      </section>

      <section id="stories" className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold">{t("home.topStories")}</h2>
        {stories.items.length === 0 ? (
          <p className="text-sm text-[var(--color-ink-muted)]">
            {lang === "hi" ? "अभी कोई प्रकाशित ख़बर नहीं है।" : "No published stories yet — editors are reviewing the first batch."}
          </p>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {stories.items.map((s) => (
              <StoryCard key={s.id} story={s} lang={lang} />
            ))}
          </div>
        )}
      </section>

      {districts.length > 0 ? (
        <section className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold">{lang === "hi" ? "ज़िले" : "Districts"}</h2>
          <ul className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-3 md:grid-cols-5">
            {districts.map((d) => (
              <li key={d.id}>
                <Link className="underline decoration-dotted" href={`/up/district/${d.slug}`}>
                  {lang === "hi" && d.name_hi ? d.name_hi : d.name_en}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <p className="text-xs text-[var(--color-ink-muted)]">{t("trust.aiAssisted")}</p>
    </div>
  );
}
