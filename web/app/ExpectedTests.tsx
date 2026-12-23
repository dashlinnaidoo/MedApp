"use client";

import { useCallback, useEffect, useState } from "react";
import { TIME_ZONE, api, formatDay, type Result } from "@/lib/api";
import type { Expected } from "@/lib/afterVisit";

const dayFrom = (n: number) => new Date(Date.now() + n * 86400000).toLocaleDateString("en-CA", { timeZone: TIME_ZONE });
const KIND = { lab: "Blood or lab test", radiology: "X-ray or scan" };

/** Tests the doctor is waiting for. With a visit, doctors can add to it. With results, staff say which one arrived. */
export default function ExpectedTests({ patientId, visitId, results, onMatched }: {
  patientId: string; visitId?: string; results?: Result[]; onMatched?: () => void;
}) {
  const [rows, setRows] = useState<Expected[] | null>(null);
  const [form, setForm] = useState({ kind: "lab", description: "", due_on: dayFrom(7) });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    api<Expected[]>(`/patients/${patientId}/expected-results`).then(setRows).catch((e) => setError(e.message));
  }, [patientId]);
  useEffect(() => { load(); }, [load, results]);

  async function send(path: string, body?: unknown) {
    setBusy(true); setError("");
    try { await api(path, { method: "POST", body: body ? JSON.stringify(body) : undefined }); load(); return true; }
    catch (e) { setError((e as Error).message); return false; }
    finally { setBusy(false); }
  }
  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (await send(`/consultations/${visitId}/expected-results`, form)) setForm({ ...form, description: "" });
  }
  const put = (part: Partial<typeof form>) => setForm({ ...form, ...part });

  if (!visitId && !rows?.length && !error) return null;
  return (
    <section className={visitId ? "card" : "scan-box"} aria-labelledby={`waiting-${visitId ?? "list"}`}>
      <h2 id={`waiting-${visitId ?? "list"}`}>Waiting for</h2>
      {visitId && <p className="muted">Tests you asked for. If a result hasn&apos;t arrived by its day, the nurse gets a task to find it.</p>}
      <ul className="history">
        {rows?.map((e) => {
          const late = e.due_on < dayFrom(0), fits = results?.filter((r) => r.kind === e.kind) ?? [];
          return (
            <li key={e.id} className="task-head">
              <div><strong>{e.description}</strong> <span className={late ? "deadline-past" : "muted"}>{late ? "Late: expected" : "expected"} by {formatDay(e.due_on)}</span></div>
              <span className="buttons">
                {fits.length > 0 && (
                  <select aria-label={`Which result is ${e.description}?`} value="" style={{ width: "auto" }} disabled={busy}
                    onChange={async (x) => { if (await send(`/expected-results/${e.id}/match`, { result_id: x.target.value })) onMatched?.(); }}>
                    <option value="">It arrived: choose the result</option>
                    {fits.map((r) => <option key={r.id} value={r.id}>{r.title}, {formatDay(r.taken_on)}</option>)}
                  </select>
                )}
                <button type="button" className="small secondary" disabled={busy} aria-label={`${e.description} is not needed any more`}
                  onClick={() => send(`/expected-results/${e.id}/cancel`)}>Not needed</button>
              </span>
            </li>
          );
        })}
      </ul>
      {visitId && (
        <form className="row" style={{ alignItems: "flex-end" }} onSubmit={add}>
          <div><label htmlFor="exp-kind">Kind</label>
            <select id="exp-kind" value={form.kind} onChange={(e) => put({ kind: e.target.value })}>
              {Object.entries(KIND).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></div>
          <div style={{ flex: "2 1 220px" }}><label htmlFor="exp-what">Which test?</label>
            <input id="exp-what" required maxLength={200} value={form.description} onChange={(e) => put({ description: e.target.value })}
              placeholder={form.kind === "lab" ? "e.g. HbA1c" : "e.g. Chest X-ray"} /></div>
          <div><label htmlFor="exp-due">Expected by</label>
            <input id="exp-due" type="date" required min={dayFrom(0)} value={form.due_on} onChange={(e) => put({ due_on: e.target.value })} /></div>
          <button type="submit" className="secondary" style={{ flex: "0 0 auto" }} disabled={busy}>Add</button>
        </form>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}

/** Straight after capturing a result: is it one the doctor was waiting for? */
export function MatchOffer({ result, onDone }: { result: Result; onDone: () => void }) {
  const [offers, setOffers] = useState<(Expected & { likely: boolean })[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<(Expected & { likely: boolean })[]>(`/results/${result.id}/expected`).then(setOffers).catch(() => {}); }, [result.id]);
  async function match(e: Expected) {
    setBusy(true); setError("");
    try { await api(`/expected-results/${e.id}/match`, { method: "POST", body: JSON.stringify({ result_id: result.id }) }); onDone(); }
    catch (x) { setError((x as Error).message); setBusy(false); }
  }
  if (!offers.length) return null;
  return (
    <div className="notice" role="status" style={{ marginTop: "0.75rem" }}>
      <p style={{ marginTop: 0 }}><strong>{result.title} is saved.</strong> Is it one of the tests the doctor is waiting for?</p>
      <span className="buttons">
        {offers.map((e) => <button key={e.id} className={e.likely ? "small" : "small secondary"} disabled={busy} onClick={() => match(e)}>Yes, {e.description}</button>)}
        <button className="small secondary" disabled={busy} onClick={onDone}>No, a different test</button>
      </span>
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  );
}
