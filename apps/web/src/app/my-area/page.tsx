"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { LocateButton } from "@/components/LocateButton";

/** Remembers the reader's constituency locally (AC code only, no account). */
export default function MyArea() {
  const router = useRouter();
  const [checked, setChecked] = useState(false);
  useEffect(() => {
    try {
      const saved = localStorage.getItem("nz_my_area");
      if (saved) {
        const a = JSON.parse(saved) as { state: string; level: string; slug: string };
        router.replace(`/${a.state.toLowerCase()}/${a.level}/${a.slug}`);
        return;
      }
    } catch {
      /* ignore */
    }
    setChecked(true);
  }, [router]);
  if (!checked) return null;
  return (
    <div className="card flex flex-col gap-3 p-5">
      <h1 className="text-xl font-semibold">My area</h1>
      <LocateButton label="Use my location" note="Your location is used once to find your constituency and is never stored." />
    </div>
  );
}
