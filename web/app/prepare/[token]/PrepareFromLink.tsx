"use client";

import { useCallback, useEffect, useState } from "react";
import PrepSteps from "../../PrepSteps";
import { api } from "@/lib/api";

/** Opened from the link in a message. The date of birth shows it is the right person, then the steps appear. */
export default function PrepareFromLink({ token }: { token: string }) {
  const link = `/prepare/${encodeURIComponent(token)}`;
  const [practice, setPractice] = useState<{ practice_name: string; practice_phone: string | null } | null>(null);
  // Kept on this page only: a shared computer forgets it when the tab closes or reloads.
  const [session, setSession] = useState<string | null>(null);
  const [born, setBorn] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api<{ practice_name: string; practice_phone: string | null }>(link, {}, null).then(setPractice).catch((e) => setError(e.message));
  }, [link]);
  const expired = useCallback(() => { setSession(null); setError("For your privacy, please give the date of birth again."); }, []);

  async function open(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      const r = await api<{ access_token: string }>(`${link}/open`, { method: "POST", body: JSON.stringify({ date_of_birth: born }) }, null);
      setSession(r.access_token);
    } catch (err) { setError((err as Error).message); }
    setBusy(false);
  }

  return (
    <main style={{ maxWidth: 720 }}>
      <h1>{practice?.practice_name ?? "Get ready for your visit"}</h1>
      {!practice && (error ? <p className="alert" role="alert">{error}</p> : <p className="muted">Loading…</p>)}
      {practice && !session && (
        <form className="card" onSubmit={open}>
          <h2>Get ready for your visit</h2>
          <p>It takes a few minutes and saves time at the front desk.</p>
          <label htmlFor="born">Date of birth of the patient</label>
          <input id="born" type="date" required value={born} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setBorn(e.target.value)} />
          <p className="muted">We ask this so nobody else can see the details.</p>
          {error && <p className="error" role="alert">{error}</p>}
          <p><button type="submit" disabled={busy}>{busy ? "Checking…" : "Continue"}</button></p>
          {practice.practice_phone && <p className="muted" style={{ marginBottom: 0 }}>Need help? Phone{" "}
            <a href={`tel:${practice.practice_phone.replace(/\s/g, "")}`}>{practice.practice_phone}</a>.</p>}
        </form>
      )}
      {session && <PrepSteps base={`${link}/prep`} token={session} onExpired={expired} />}
    </main>
  );
}
