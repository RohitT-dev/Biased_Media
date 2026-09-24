"use client";

import { useEffect, useState } from "react";

import type { Lang } from "@nazariya/i18n";

import { needsInstallForPush, pushSupported, savedTopics, subscribeToTopic, unsubscribeFromTopic } from "@/lib/push";

/** "Get alerts for <area>": at most one notification a day, only for editor-published stories. */
export function AlertButton({ topic, areaName, lang }: { topic: string; areaName: string; lang: Lang }) {
  const [on, setOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [supported, setSupported] = useState(true);

  useEffect(() => {
    setSupported(pushSupported());
    setOn(savedTopics().includes(topic));
  }, [topic]);

  if (!supported) return null;
  if (needsInstallForPush()) {
    return (
      <p className="text-xs text-[var(--color-ink-muted)]">
        {lang === "hi"
          ? "अलर्ट के लिए: शेयर → होम स्क्रीन पर जोड़ें, फिर यहाँ से चालू करें।"
          : "For alerts on iPhone: Share → Add to Home Screen, then turn them on from the app."}
      </p>
    );
  }

  async function toggle() {
    setBusy(true);
    setMsg(null);
    try {
      if (on) {
        await unsubscribeFromTopic(topic);
        setOn(false);
      } else {
        await subscribeToTopic(topic, lang);
        setOn(true);
        setMsg(lang === "hi" ? "चालू — दिन में अधिकतम एक अलर्ट।" : "On — at most one alert a day.");
      }
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Couldn't change alerts.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-1">
      <button type="button" onClick={toggle} disabled={busy} className="rounded-md border border-[var(--color-line)] px-3 py-1.5 text-sm">
        {on
          ? lang === "hi" ? `${areaName} के अलर्ट बंद करें` : `Turn off alerts for ${areaName}`
          : lang === "hi" ? `${areaName} के अलर्ट पाएँ` : `Get alerts for ${areaName}`}
      </button>
      {msg ? <p className="text-xs text-[var(--color-ink-muted)]">{msg}</p> : null}
    </div>
  );
}
