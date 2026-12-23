"use client";

import { useEffect, useState } from "react";
import { api, rands } from "@/lib/api";

type Price = { code: string; description: string; amount_cents: number; shown: boolean };
type Answers = { opening_hours: string | null; directions: string | null; emergency_note: string | null; prices: Price[] };

/** What the automatic reply in Messages may tell patients. */
export default function PatientAnswers() {
  const [form, setForm] = useState<Answers | null>(null);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<Answers>("/practice/answers").then(setForm).catch((e) => setError(e.message)); }, []);
  const change = (part: Partial<Answers>) => { setForm({ ...form!, ...part }); setSaved(false); };

  async function save(e: React.FormEvent) {
    e.preventDefault(); setError(""); setSaved(false); setBusy(true);
    try {
      setForm(await api<Answers>("/practice/answers", { method: "PUT", body: JSON.stringify({
        ...form, prices: form!.prices.filter((p) => p.shown).map((p) => p.code) }) }));
      setSaved(true);
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  const box = (k: "opening_hours" | "directions" | "emergency_note", label: string, example: string, max = 1000) => (
    <div>
      <label htmlFor={`a-${k}`}>{label}</label>
      <textarea id={`a-${k}`} rows={3} maxLength={max} placeholder={example} value={form?.[k] ?? ""} onChange={(e) => change({ [k]: e.target.value })} />
    </div>
  );
  if (!form) return error ? <p className="alert" role="alert">{error}</p> : null;
  return (
    <form className="card" onSubmit={save} id="answers">
      <h2>Answers for patients</h2>
      <p className="muted">When a patient asks in Messages, they get these straight away, exactly as you write them. If you leave
        one empty, the question goes to reception.</p>
      <div className="row" style={{ alignItems: "flex-start" }}>
        {box("opening_hours", "Opening hours", "Monday to Friday 08:00 to 17:00")}
        {box("directions", "How to find you", "Opposite the library. Parking is behind the building.")}
      </div>
      {box("emergency_note", "After an emergency message, also say", "After hours, phone the doctor on call on 012 000 0000.", 500)}
      <p className="muted" style={{ margin: "0.3rem 0 0" }}>Patients always see the numbers 112 and 10177 first, and then this.</p>
      <fieldset className="price-list">
        <legend>Prices patients can see</legend>
        {form.prices.length === 0 && <p className="muted">Your price list is empty.</p>}
        {form.prices.map((p) => (
          <label key={p.code}>
            <input type="checkbox" checked={p.shown} onChange={(e) => change({
              prices: form.prices.map((x) => (x.code === p.code ? { ...x, shown: e.target.checked } : x)) })} />
            {p.description} <span className="muted">{rands(p.amount_cents)}</span>
          </label>
        ))}
      </fieldset>
      {error && <p className="error" role="alert">{error}</p>}
      <p className="buttons"><button type="submit" disabled={busy}>Save answers</button>
        {saved && <span className="ok" role="status">Saved. Patients get these answers from now on.</span>}</p>
    </form>
  );
}
