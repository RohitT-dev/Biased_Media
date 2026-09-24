import type { Metadata } from "next";

export const metadata: Metadata = { title: "Offline" };
export const dynamic = "force-static";

/** Shown by the service worker when a page isn't cached and there's no network. */
export default function Offline() {
  return (
    <div className="card flex flex-col gap-3 p-6">
      <h1 className="text-xl font-semibold">You're offline</h1>
      <p className="text-[var(--color-ink-muted)]">
        Pages and map areas you opened recently are still available. Reconnect to see the latest stories.
      </p>
      <p className="text-[var(--color-ink-muted)]">आप ऑफ़लाइन हैं। हाल में खोले गए पेज और नक्शे अब भी उपलब्ध हैं।</p>
      <a href="/my-area" className="underline">
        Open my area
      </a>
    </div>
  );
}
