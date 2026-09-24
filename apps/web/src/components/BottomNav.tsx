import Link from "next/link";

import type { Lang } from "@nazariya/i18n";

/** Mobile-first bottom tabs (PWA). Mirrors the planned native-app navigation. */
export function BottomNav({ lang }: { lang: Lang }) {
  const items = [
    { href: "/up", en: "Map", hi: "नक्शा" },
    { href: "/my-area", en: "My area", hi: "मेरा क्षेत्र" },
    { href: "/#stories", en: "Stories", hi: "ख़बरें" },
    { href: "/methodology", en: "About", hi: "जानकारी" },
  ];
  return (
    <nav
      aria-label="Primary"
      className="fixed inset-x-0 bottom-0 z-20 grid grid-cols-4 border-t border-[var(--color-line)] bg-[var(--color-surface)] md:hidden"
    >
      {items.map((i) => (
        <Link key={i.href} href={i.href} className="flex min-h-14 items-center justify-center text-sm">
          {lang === "hi" ? i.hi : i.en}
        </Link>
      ))}
    </nav>
  );
}
