"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, formatDate, formatDay } from "@/lib/api";
import type { Referral } from "@/lib/visitFlow";

const SPECIALITIES = ["Cardiologist", "Dermatologist", "ENT surgeon", "General surgeon", "Gynaecologist", "Neurologist", "Ophthalmologist",
  "Orthopaedic surgeon", "Paediatrician", "Physician", "Physiotherapist", "Psychiatrist", "Psychologist", "Radiologist", "Urologist"];
const EMPTY = { to_name: "", to_speciality: "", reason: "" };
const inWeeks = (n: number) => new Date(Date.now() + n * 7 * 86400000).toLocaleDateString("en-CA");

/** Letters to other doctors, started from this visit. ``saveNotes`` runs first, so the letter has the newest text. */
export default function Referrals({ consultationId, saveNotes }: { consultationId: string; saveNotes: () => Promise<boolean> }) {
  const [rows, setRows] = useState<Referral[]>([]);
  const [form, setForm] = useState<(typeof EMPTY & { request_id: string }) | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    api<Referral[]>(`/consultations/${consultationId}/referrals`).then(setRows).catch((e) => setError(e.message));
  }, [consultationId]);
  useEffect(() => { load(); }, [load]);
  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setForm((f) => f && { ...f, [k]: e.target.value });

  async function write(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      if (!(await saveNotes())) { setError("Save your notes first, so the letter has the newest text."); return; }
      await api(`/consultations/${consultationId}/referrals`, { method: "POST", body: JSON.stringify(form) });
      setForm(null); load();
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <section className="card">
      <h2>Referral letters</h2>
      {rows.map((r) => <Letter key={r.id} r={r} onChanged={load} />)}
      {error && <p className="alert" role="alert">{error}</p>}
      {form ? (
        <form className="scan-box" onSubmit={write}>
          <div className="row" style={{ alignItems: "flex-end" }}>
            <div><label htmlFor="ref-name">To (name of the doctor or clinic)</label>
              <input id="ref-name" required maxLength={200} value={form.to_name} onChange={set("to_name")} /></div>
            <div><label htmlFor="ref-spec">Speciality</label>
              <input id="ref-spec" list="specialities" maxLength={100} value={form.to_speciality} onChange={set("to_speciality")} />
              <datalist id="specialities">{SPECIALITIES.map((x) => <option key={x} value={x} />)}</datalist></div>
          </div>
          <label htmlFor="ref-reason">Why are you referring the patient?</label>
          <textarea id="ref-reason" rows={2} maxLength={2000} value={form.reason} onChange={set("reason")} />
          <div className="buttons" style={{ marginTop: "0.9rem" }}>
            <button type="submit" className="small" disabled={busy}>Write the letter</button>
            <button type="button" className="small secondary" onClick={() => setForm(null)}>Cancel</button>
          </div>
        </form>
      ) : (
        <button type="button" className="secondary" onClick={() => setForm({ ...EMPTY, request_id: crypto.randomUUID?.() ?? uuid() })}>Refer this patient</button>
      )}
    </section>
  );
}

// randomUUID only exists on https and localhost, and tablets on the practice's Wi-Fi use http.
const uuid = () => "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
  (+c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (+c / 4)))).toString(16));

function Letter({ r, onChanged }: { r: Referral; onChanged: () => void }) {
  const [letter, setLetter] = useState(r.letter);
  const [chase, setChase] = useState(inWeeks(4));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const to = `${r.to_name}${r.to_speciality && `, ${r.to_speciality.toLowerCase()}`}`;
  const run = (fn: () => Promise<unknown>) => async () => {
    setBusy(true); setError("");
    try { await fn(); onChanged(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const save = () => api(`/referrals/${r.id}`, { method: "PATCH", body: JSON.stringify({ letter }) });
  const issue = async () => {
    if (letter !== r.letter) await save();
    await api(`/referrals/${r.id}/issue`, { method: "POST", body: JSON.stringify({ follow_up_on: chase || null }) });
  };
  useEffect(() => {
    if (letter === r.letter) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [letter, r.letter]);

  if (r.status !== "draft") return (
    <p className="rx"><strong>{to}</strong> <span className="pill s-completed">Issued</span>{" "}
      <Link href={`/referral/${r.id}`} target="_blank">Print the letter</Link>
      <br /><span className="muted">Issued {r.issued_at && formatDate(r.issued_at)}{r.follow_up_on && `. We ask whether they were seen from ${formatDay(r.follow_up_on)}`}.</span></p>
  );
  return (
    <div className="rx">
      <p style={{ margin: 0 }}><strong>{to}</strong> <span className="pill s-draft">Draft</span></p>
      <label htmlFor={`letter-${r.id}`}>Letter</label>
      <textarea id={`letter-${r.id}`} rows={12} value={letter} onChange={(e) => setLetter(e.target.value)} />
      <div className="row" style={{ alignItems: "flex-end" }}>
        <div style={{ flex: "0 1 260px" }}><label htmlFor={`chase-${r.id}`}>Ask if they were seen from</label>
          <input id={`chase-${r.id}`} type="date" min={inWeeks(0)} value={chase} onChange={(e) => setChase(e.target.value)} /></div>
        <div className="buttons">
          <button className="small" disabled={busy} onClick={run(issue)}>Issue the letter</button>
          <button className="small secondary" disabled={busy || letter === r.letter} onClick={run(save)}>Save draft</button>
          <button className="small secondary" disabled={busy} onClick={run(() => api(`/referrals/${r.id}`, { method: "DELETE" }))}>Throw away</button>
        </div>
      </div>
      <p className="muted" style={{ marginBottom: 0 }}>After it is issued the letter can be printed, and can&apos;t be changed.</p>
      {error && <p className="alert" role="alert">{error}</p>}
    </div>
  );
}
