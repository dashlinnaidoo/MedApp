"use client";

import { useState } from "react";
import { api, formatTime, rxLine, setToken, type Me, type Prescription } from "@/lib/api";
import type { Clash } from "@/lib/notes";
import type { SaveState } from "@/lib/useNotes";

const BOXES: Record<string, string> = {
  symptoms: "Symptoms", examination: "Examination", diagnoses: "Diagnosis", procedures: "Price list codes",
  treatment_plan: "Treatment plan", prescriptions: "Prescriptions", follow_up: "Follow-up", sick_note_days: "Sick note days",
  sick_note_from: "Sick note start", sick_note_fitness: "Fitness for work", sick_note_show_diagnosis: "Diagnosis on the sick note",
  notes: "Consultation notes", patient_summary: "Summary for the patient", bill_to: "Bill to", billing_note: "Message about billing",
  procedures_note: "Procedures done", vitals: "Vitals", "vitals.bp_systolic": "BP systolic", "vitals.bp_diastolic": "BP diastolic",
  "vitals.pulse": "Pulse", "vitals.temperature_c": "Temperature", "vitals.resp_rate": "Breathing rate", "vitals.spo2": "Oxygen",
  "vitals.weight_kg": "Weight", "vitals.height_cm": "Height", "vitals.glucose_mmol": "Glucose",
};
const boxName = (field: string) => BOXES[field] ?? field;

/** Any box as text a person can read and copy. */
function words(field: string, v: unknown): string {
  if (v == null || v === "" || (Array.isArray(v) && !v.length)) return "(empty)";
  if (field === "prescriptions") return (v as Prescription[]).map((r) => rxLine(r) + (r.instructions ? `. ${r.instructions}` : "")).join("\n");
  if (field === "diagnoses" || field === "procedures")
    return (v as { code: string; description: string }[]).map((d) => `${d.code} ${d.description}`).join("\n");
  if (field === "vitals") return Object.entries(v as Record<string, number | null>).filter(([, x]) => x != null)
    .map(([k, x]) => `${boxName(`vitals.${k}`)} ${x}`).join(", ");
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return String(v).replaceAll("_", " ");
}

/**
 * Whether the notes are saved, and everything that can stop them: another screen changed the
 * same box, the sign-in ran out, no connection, or the visit was signed somewhere else.
 */
export default function SaveStatus({ me, state, unsaved, checkVitals, signed, clashes, news, left, onChoose, onSignedIn, onDismissNews, onDismissLeft }: {
  me: Me; state: SaveState; unsaved: boolean; checkVitals: boolean; signed: boolean; clashes: Clash[]; news: string[]; left: Clash[];
  onChoose: (clash: Clash, value: unknown) => void; onSignedIn: () => void; onDismissNews: () => void; onDismissLeft: () => void;
}) {
  const line = clashes.length ? "Not saved: choose which text to keep." : state.kind === "saving" ? "Saving…"
    : state.kind === "signed-out" ? "Not saved: you are signed out."
    : left.length ? "This visit was signed before your text was saved."
    : state.kind === "failed" ? `Not saved. ${state.message}${state.retry ? " Trying again by itself." : ""}`
    : signed ? (unsaved ? "This record is signed. Give a reason to save your change." : "")
    : checkVitals ? "Not saved yet: check the numbers under Vitals. Everything else is saved."
    : unsaved ? "Not saved yet" : state.kind === "saved" ? `Saved at ${formatTime(state.at.toISOString())}` : "Notes save by themselves while you type.";
  const wrong = clashes.length > 0 || left.length > 0 || state.kind === "failed" || state.kind === "signed-out";
  return (
    <>
      {line && <p className={`save-line ${wrong ? "error" : "muted"}`} role="status">{line}
        {(clashes.length > 0 || left.length > 0 || state.kind === "signed-out") && <>{" "}<button className="link"
          onClick={() => document.querySelector(".clash")?.scrollIntoView({ block: "center" })}>Show me</button></>}</p>}
      {state.kind === "signed-out" && <SignInAgain me={me} onDone={onSignedIn} />}
      {clashes.length > 0 && (
        <section className="card clash" role="alert">
          <h2>These notes were changed on another screen</h2>
          <p>Both texts are below and nothing is lost. Choose what to keep. Notes save by themselves again after that.</p>
          {clashes.map((x) => <ClashChoice key={x.field} clash={x} onChoose={(v) => onChoose(x, v)} />)}
        </section>
      )}
      {left.length > 0 && (
        <section className="card clash" role="alert">
          <h2>This visit was signed before your text was saved</h2>
          <p>The signed record is shown below. What you typed here isn&apos;t in it. Copy what you need, so the doctor can add it as an amendment.</p>
          {left.map((x, i) => (
            <div key={i}><h3>{boxName(x.field)}</h3><pre className="typed">{words(x.field, x.mine)}</pre></div>
          ))}
          <p><button className="small secondary" onClick={onDismissLeft}>I don&apos;t need this text any more</button></p>
        </section>
      )}
      {news.length > 0 && clashes.length === 0 && (
        <p className="notice" role="status">Changed on another screen and now shown here: <strong>{news.map(boxName).join(", ")}</strong>.
          Your own changes were kept too.{" "}<button className="link" onClick={onDismissNews}>Got it</button></p>
      )}
    </>
  );
}

function ClashChoice({ clash, onChoose }: { clash: Clash; onChoose: (value: unknown) => void }) {
  const { field, mine, theirs } = clash;
  const text = typeof mine === "string" && typeof theirs === "string" && !!mine && !!theirs && !["bill_to", "follow_up", "sick_note_from", "sick_note_fitness"].includes(field);
  return (
    <div role="group" aria-label={boxName(field)}>
      <h3>{boxName(field)}</h3>
      <div className="clash-sides">
        <div><strong>Typed on this screen</strong><pre className="typed">{words(field, mine)}</pre>
          <button className="small" onClick={() => onChoose(mine)}>Keep this screen&apos;s</button></div>
        <div><strong>Saved from the other screen</strong><pre className="typed">{words(field, theirs)}</pre>
          <button className="small" onClick={() => onChoose(theirs)}>Keep the other screen&apos;s</button></div>
      </div>
      {text && <p><button className="small secondary" onClick={() => onChoose(`${theirs}\n${mine}`)}>Keep both, one under the other</button></p>}
    </div>
  );
}

/** Sign in without leaving the page, so what was typed is still there. */
function SignInAgain({ me, onDone }: { me: Me; onDone: () => void }) {
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const { access_token } = await api<{ access_token: string }>("/auth/login", {
        method: "POST", body: JSON.stringify({ email: me.email, password, mfa_code: code || null }) }, null);
      setToken(access_token);
      onDone();
    } catch (err) { setError((err as Error).message); }
  }
  return (
    <form className="card clash" onSubmit={submit} aria-label="Sign in again">
      <h2>You have been signed out</h2>
      <p>What you typed is still on this page. Sign in again as {me.full_name} to save it.</p>
      <div className="row" style={{ alignItems: "flex-end" }}>
        <div><label htmlFor="again-password">Password</label>
          <input id="again-password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
        <div><label htmlFor="again-code">Code from your authenticator app (if you use one)</label>
          <input id="again-code" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} /></div>
        <button type="submit" style={{ flex: "0 0 auto" }}>Sign in and save</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  );
}
