"use client";

import type { Session } from "@supabase/supabase-js";
import { useQuery } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import type { Me } from "@nazariya/api-client";
import { qk } from "@nazariya/api-client";

import { api } from "@/lib/api";
import { supabase } from "@/lib/supabase";

const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext);

/** Email one-time-code login via Supabase Auth; the API then checks the user's editorial role. */
export function AuthGate({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null | undefined>(undefined);

  useEffect(() => {
    const sb = supabase();
    sb.auth.getSession().then(({ data }) => setSession(data.session));
    const { data } = sb.auth.onAuthStateChange((_e, s) => setSession(s));
    return () => data.subscription.unsubscribe();
  }, []);

  const me = useQuery({ queryKey: qk.admin.me, queryFn: api.admin.me, enabled: Boolean(session) });

  if (session === undefined) return <p className="p-6 text-sm">Loading…</p>;
  if (!session) return <Login />;
  if (me.isError) {
    return (
      <div className="p-6 text-sm">
        <p>This account ({session.user.email}) has no editorial role yet.</p>
        <p className="mt-1 text-[var(--color-ink-muted)]">
          An owner must add it: <code>insert into user_roles values ('{session.user.id}', 'reviewer');</code>
        </p>
        <button className="btn mt-3" onClick={() => supabase().auth.signOut()}>
          Sign out
        </button>
      </div>
    );
  }
  if (!me.data) return <p className="p-6 text-sm">Checking role…</p>;
  return <MeContext.Provider value={me.data}>{children}</MeContext.Provider>;
}

function Login() {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function send() {
    setError(null);
    const { error } = await supabase().auth.signInWithOtp({ email, options: { shouldCreateUser: false } });
    if (error) setError(error.message);
    else setSent(true);
  }

  async function verify() {
    setError(null);
    const { error } = await supabase().auth.verifyOtp({ email, token: code, type: "email" });
    if (error) setError(error.message);
  }

  return (
    <div className="mx-auto mt-24 flex max-w-sm flex-col gap-3 p-6">
      <h1 className="text-xl font-semibold">Nazariya admin</h1>
      <input className="btn" type="email" placeholder="you@example.org" value={email} onChange={(e) => setEmail(e.target.value)} />
      {sent ? (
        <>
          <input className="btn" inputMode="numeric" placeholder="6-digit code" value={code} onChange={(e) => setCode(e.target.value)} />
          <button className="btn btn-primary" onClick={verify} disabled={code.length < 6}>
            Verify
          </button>
        </>
      ) : (
        <button className="btn btn-primary" onClick={send} disabled={!email.includes("@")}>
          Email me a code
        </button>
      )}
      {error ? <p className="text-sm text-[var(--color-neg)]">{error}</p> : null}
      <p className="text-xs text-[var(--color-ink-muted)]">Accounts are invite-only. Turn on MFA for admin roles in Supabase.</p>
    </div>
  );
}
