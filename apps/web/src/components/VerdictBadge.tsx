import { VERDICTS, type Verdict } from "@nazariya/core";
import type { Lang } from "@nazariya/i18n";

const toneClass = {
  pos: "border-[var(--color-pos)] text-[var(--color-pos)]",
  warn: "border-[var(--color-warn)] text-[var(--color-warn)]",
  neg: "border-[var(--color-neg)] text-[var(--color-neg)]",
  muted: "border-[var(--color-line)] text-[var(--color-ink-muted)]",
} as const;

/** Icon + text, never colour alone. */
export function VerdictBadge({ verdict, lang = "en" }: { verdict: Verdict; lang?: Lang }) {
  const v = VERDICTS[verdict];
  return (
    <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium ${toneClass[v.tone]}`}>
      <span aria-hidden>{v.icon}</span>
      {lang === "hi" ? v.hi : v.en}
    </span>
  );
}
