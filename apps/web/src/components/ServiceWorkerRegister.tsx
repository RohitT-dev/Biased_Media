"use client";

import { useEffect } from "react";

import { API_BASE_URL } from "@/lib/api";

/** Registers /sw.js in production (or when NEXT_PUBLIC_SW_DEV=1) so the app works offline and can receive push. */
export function ServiceWorkerRegister() {
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    if (process.env.NODE_ENV !== "production" && process.env.NEXT_PUBLIC_SW_DEV !== "1") return;
    const api = new URL(API_BASE_URL).origin;
    navigator.serviceWorker.register(`/sw.js?api=${encodeURIComponent(api)}`, { scope: "/" }).catch(() => {
      /* non-fatal: site still works without offline support */
    });
  }, []);
  return null;
}
