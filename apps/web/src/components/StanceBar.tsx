import { stanceLabel } from "@nazariya/core";
import type { Lang } from "@nazariya/i18n";
import { stanceColor } from "@nazariya/tokens";

/** Centred −2..+2 bar with the reasoning one tap away (<details>). Never a bare number. */
export function StanceBar({
  party,
  score,
  reasoning,
  lang = "en",
}: {
  party: string;
  score: number;
  reasoning: string;
  lang?: Lang;
}) {
  const pct = (Math.abs(score) / 2) * 50;
  const left = score < 0 ? 50 - pct : 50;
  return (
    <details className="group">
      <summary className="flex cursor-pointer list-none items-center gap-3 text-sm">
        <span className="w-16 shrink-0 font-medium">{party}</span>
        <span className="relative h-2 flex-1 rounded-full bg-[var(--color-surface-muted)]" aria-hidden>
          <span className="absolute top-0 h-2 w-px bg-[var(--color-ink-muted)]" style={{ left: "50%" }} />
          <span className="absolute top-0 h-2 rounded-full" style={{ left: `${left}%`, width: `${Math.max(pct, 2)}%`, background: stanceColor(score) }} />
        </span>
        <span className="w-32 shrink-0 text-right text-xs text-[var(--color-ink-muted)]">{stanceLabel(score, lang)}</span>
      </summary>
      <p className="mt-2 pl-16 text-sm text-[var(--color-ink-muted)]">{reasoning}</p>
    </details>
  );
}
