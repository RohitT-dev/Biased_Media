import Link from "next/link";

import type { Lang } from "@nazariya/i18n";

import { LangToggle } from "./LangToggle";

export function Header({ lang, name, tagline }: { lang: Lang; name: string; tagline: string }) {
  return (
    <header className="border-b border-[var(--color-line)] bg-[var(--color-surface)]">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
        <Link href="/" className="flex flex-col leading-tight">
          <span className="text-lg font-semibold tracking-tight">{name}</span>
          <span className="text-xs text-[var(--color-ink-muted)]">{tagline}</span>
        </Link>
        <nav className="hidden items-center gap-5 text-sm md:flex">
          <Link href="/up">{lang === "hi" ? "नक्शा" : "Map"}</Link>
          <Link href="/#stories">{lang === "hi" ? "ख़बरें" : "Stories"}</Link>
          <Link href="/methodology">{lang === "hi" ? "हम कैसे काम करते हैं" : "How we work"}</Link>
          <LangToggle lang={lang} />
        </nav>
        <div className="md:hidden">
          <LangToggle lang={lang} />
        </div>
      </div>
    </header>
  );
}
