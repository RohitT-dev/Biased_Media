"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { browserApi } from "@/lib/api";

const MY_AREA_KEY = "nz_my_area";

/** One-time geolocation → constituency. Only the AC code is kept (in localStorage); coordinates are discarded. */
export function LocateButton({ label, note }: { label: string; note: string }) {
  const router = useRouter();
  const [status, setStatus] = useState<string | null>(null);

  function locate() {
    if (!("geolocation" in navigator)) {
      setStatus("Location isn't available in this browser.");
      return;
    }
    setStatus("Finding your constituency…");
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          const r = await browserApi.public.locate(pos.coords.latitude, pos.coords.longitude);
          const unit = r.ac ?? r.district;
          if (!unit) {
            setStatus("We don't cover this area yet — Uttar Pradesh first.");
            return;
          }
          try {
            localStorage.setItem(MY_AREA_KEY, JSON.stringify({ level: unit.level, slug: unit.slug, state: unit.state_code }));
          } catch {
            /* private mode — fine */
          }
          router.push(`/${unit.state_code.toLowerCase()}/${unit.level}/${unit.slug}`);
        } catch {
          setStatus("Couldn't look up your area right now. Please pick it from the map.");
        }
      },
      () => setStatus("Location permission denied — pick your area on the map instead."),
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 600_000 },
    );
  }

  return (
    <div className="flex flex-col gap-1">
      <button type="button" onClick={locate} className="rounded-md bg-[var(--color-accent)] px-4 py-2 text-white">
        {label}
      </button>
      <p className="text-xs text-[var(--color-ink-muted)]">{status ?? note}</p>
    </div>
  );
}
