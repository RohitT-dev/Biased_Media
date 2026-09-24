import Link from "next/link";

import type { StoryCard as Story } from "@nazariya/api-client";
import { formatRelative } from "@nazariya/core";
import type { Lang } from "@nazariya/i18n";

export function StoryCard({ story, lang = "en" }: { story: Story; lang?: Lang }) {
  return (
    <Link href={`/story/${story.id}`} className="card block p-4 transition-colors hover:border-[var(--color-accent)]">
      <h3 className="font-medium leading-snug">{story.title}</h3>
      {story.summary ? <p className="mt-1 line-clamp-2 text-sm text-[var(--color-ink-muted)]">{story.summary}</p> : null}
      <p className="mt-2 text-xs text-[var(--color-ink-muted)]">
        {story.outlet_count} {lang === "hi" ? "संस्थान" : story.outlet_count === 1 ? "outlet" : "outlets"} ·{" "}
        {formatRelative(story.last_seen_at, new Date(), lang)}
      </p>
    </Link>
  );
}
