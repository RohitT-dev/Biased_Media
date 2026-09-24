/** Every number carries its source + a Govt-reported badge when it's self-reported by government. */
export function SourceChip({
  source,
  url,
  period,
  govtReported,
  govtLabel = "Govt-reported",
}: {
  source: string;
  url?: string | null;
  period?: string | null;
  govtReported?: boolean;
  govtLabel?: string;
}) {
  const text = [source, period].filter(Boolean).join(" · ");
  return (
    <span className="inline-flex flex-wrap items-center gap-1 text-xs text-[var(--color-ink-muted)]">
      {url ? (
        <a href={url} target="_blank" rel="noreferrer" className="underline decoration-dotted">
          {text}
        </a>
      ) : (
        text
      )}
      {govtReported ? <span className="rounded border border-[var(--color-line)] px-1">{govtLabel}</span> : null}
    </span>
  );
}
