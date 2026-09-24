"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { supabase } from "@/lib/supabase";

import { useMe } from "./AuthGate";

const LINKS = [
  { href: "/", label: "Review queue" },
  { href: "/stories", label: "Stories" },
  { href: "/models", label: "Models & routing" },
  { href: "/pipeline", label: "Pipeline health" },
];

export function Nav() {
  const path = usePathname();
  const me = useMe();
  if (!me) return null;
  return (
    <nav className="flex w-56 shrink-0 flex-col gap-1 border-r border-[var(--color-line)] bg-[var(--color-surface)] p-4 text-sm">
      <p className="mb-3 font-semibold">Nazariya admin</p>
      {LINKS.map((l) => (
        <Link
          key={l.href}
          href={l.href}
          className={`rounded-md px-2 py-1.5 ${path === l.href ? "bg-[var(--color-surface-muted)] font-medium" : ""}`}
        >
          {l.label}
        </Link>
      ))}
      <div className="mt-auto text-xs text-[var(--color-ink-muted)]">
        <p>{me.email}</p>
        <p>Role: {me.role}</p>
        <button className="mt-2 underline" onClick={() => supabase().auth.signOut()}>
          Sign out
        </button>
      </div>
    </nav>
  );
}
