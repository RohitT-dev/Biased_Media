"use client";

import { useRouter } from "next/navigation";

import type { Lang } from "@nazariya/i18n";

export function LangToggle({ lang }: { lang: Lang }) {
  const router = useRouter();
  const next: Lang = lang === "hi" ? "en" : "hi";
  return (
    <button
      type="button"
      className="rounded-md border border-[var(--color-line)] px-2 py-1 text-sm"
      onClick={() => {
        document.cookie = `nz_lang=${next}; path=/; max-age=31536000; samesite=lax`;
        router.refresh();
      }}
    >
      {next === "hi" ? "हिन्दी" : "English"}
    </button>
  );
}
