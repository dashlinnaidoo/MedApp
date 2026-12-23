"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import StaffNav from "../StaffNav";
import TwoStepSetup from "../TwoStepSetup";
import { ApiError, api, getToken, setToken, type Me } from "@/lib/api";

/** Everyone's own two-step sign-in. When the practice requires it, this is the first screen
 *  for someone who doesn't have it yet, and nothing else opens until it is on. */
export default function TwoStep() {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [done, setDone] = useState(false);
  const [first, setFirst] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    if (!getToken()) { router.push("/"); return; }
    try {
      const m = await api<Me>("/auth/me");
      setMe(m);
      if (m.must_set_up_mfa) setFirst(true);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) router.push("/");
      else setError("We couldn't load your sign-in settings. Check your internet connection and try again.");
    }
  }, [router]);
  useEffect(() => { load(); }, [load]);

  const must = !!me?.must_set_up_mfa;
  return (
    <>
      {/* The menu only appears once the rest of MediFlow works for them. */}
      {must ? <header className="top"><div className="brand"><i aria-hidden />MediFlow</div></header> : <StaffNav me={me} />}
      <main>
        <h1>{must ? "Set up two-step sign-in" : "Sign-in security"}</h1>
        {error && <p className="alert" role="alert">{error}</p>}
        {done && <p className="ok" role="status">Two-step sign-in is on. From now on you need your password and a code from your phone.</p>}
        {me && (
          <section className="card" style={{ maxWidth: 640 }}>
            {must
              ? <p>Your practice asks everyone to use two-step sign-in. It keeps patients&apos; records safe even if
                  someone finds out your password. It takes a few minutes, and you need your phone.</p>
              : <p>Two-step sign-in is <strong>{me.mfa_enabled ? "on" : "off"}</strong> for {me.email}.{" "}
                  {!me.mfa_enabled && "With it, someone who finds out your password still can't open patients' records."}</p>}
            {done && first
              ? <p><button onClick={() => router.push(me.role === "billing_admin" ? "/billing" : "/reception")}>Go to MediFlow</button></p>
              : <TwoStepSetup hasIt={!!me.mfa_enabled} onDone={() => { setDone(true); load(); }} />}
            {must && <p className="muted">Not now? <a href="#" onClick={(e) => { e.preventDefault(); setToken(null); router.push("/"); }}>Sign out</a></p>}
          </section>
        )}
      </main>
    </>
  );
}
