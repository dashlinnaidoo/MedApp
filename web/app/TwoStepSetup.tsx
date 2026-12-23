"use client";

import { useState } from "react";
import { api, setToken } from "@/lib/api";

type Key = { secret: string; otpauth_uri: string };

/** Adds an authenticator app to the signed-in person's account. It starts working after a first right code. */
export default function TwoStepSetup({ hasIt, onDone }: { hasIt: boolean; onDone: () => void }) {
  const [key, setKey] = useState<Key | null>(null);
  const [moving, setMoving] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(work: () => Promise<void>) {
    setError(""); setBusy(true);
    try { await work(); setCode(""); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  const start = () => run(async () =>
    setKey(await api<Key>("/auth/mfa/setup", { method: "POST", body: JSON.stringify({ code: code || null }) })));

  const confirm = () => run(async () => {
    const r = await api<{ access_token: string }>("/auth/mfa/confirm", { method: "POST", body: JSON.stringify({ code }) });
    setToken(r.access_token);
    setKey(null); setMoving(false);
    onDone();
  });

  const codeBox = (text: string) => (
    <>
      <label htmlFor="two-step-code">{text}</label>
      <input id="two-step-code" inputMode="numeric" autoComplete="one-time-code" maxLength={7} value={code} required
        onChange={(e) => setCode(e.target.value)} style={{ maxWidth: 220 }} />
    </>
  );
  const problem = error && <p className="error" role="alert">{error}</p>;

  if (key) return (
    <form onSubmit={(e) => { e.preventDefault(); confirm(); }}>
      <ol style={{ paddingLeft: "1.2rem" }}>
        <li>Install Google Authenticator or Microsoft Authenticator on your phone.</li>
        <li>In that app, choose to add an account with a setup key. Type this key, and MediFlow as the name:
          <p><code style={{ fontSize: "1.2rem", overflowWrap: "anywhere" }}>{key.secret.match(/.{1,4}/g)?.join(" ")}</code></p>
          <p className="muted">On this phone already? <a href={key.otpauth_uri}>Open my authenticator app</a>.</p></li>
        <li>Type the 6-digit code it shows for MediFlow.</li>
      </ol>
      {codeBox("6-digit code")}
      {problem}
      <p><button type="submit" disabled={busy}>Turn on two-step sign-in</button></p>
    </form>
  );

  if (hasIt && !moving) return (
    <p><button className="secondary" onClick={() => setMoving(true)}>Move to a new phone</button></p>
  );

  return (
    <form onSubmit={(e) => { e.preventDefault(); start(); }}>
      {hasIt && codeBox("Code from the phone you use now")}
      {hasIt && <p className="muted">Lost that phone? Ask the practice manager to reset your two-step sign-in.</p>}
      {problem}
      <p className="row">
        <button type="submit" disabled={busy} style={{ flex: "0 0 auto" }}>{hasIt ? "Next" : "Set up two-step sign-in"}</button>
        {hasIt && <button type="button" className="secondary" style={{ flex: "0 0 auto" }}
          onClick={() => { setMoving(false); setError(""); setCode(""); }}>Cancel</button>}
      </p>
    </form>
  );
}
