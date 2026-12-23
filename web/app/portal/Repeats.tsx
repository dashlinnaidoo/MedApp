"use client";

import { useCallback, useEffect, useState } from "react";
import { api, formatDate, type ApiError } from "@/lib/api";
import { repeatsLeft, type MyRepeat, type RepeatMedicine } from "@/lib/afterVisit";

const STATUS: Record<MyRepeat["status"], { text: string; pill: string }> = {
  requested: { text: "Waiting for the doctor", pill: "s-pending" },
  approved: { text: "Ready", pill: "s-completed" },
  declined: { text: "Not repeated", pill: "s-rejected" },
  visit: { text: "Please book a visit", pill: "s-pending" },
};

/** Ask for more of a medicine without phoning. A doctor looks at every request. */
export default function Repeats({ token, onOpenVisit, onBook }: { token: string; onOpenVisit: (id: string) => void; onBook: () => void }) {
  const [data, setData] = useState<{ medicines: RepeatMedicine[]; requests: MyRepeat[] } | null>(null);
  const [asking, setAsking] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState("");
  const load = useCallback(() => {
    api<{ medicines: RepeatMedicine[]; requests: MyRepeat[] }>("/portal/repeats", {}, token).then(setData)
      .catch((e: ApiError) => setError(e.status ? e.message : "We couldn't load your medicines. Check your internet connection and try again."));
  }, [token]);
  useEffect(() => { load(); }, [load]);

  async function ask(m: RepeatMedicine) {
    setBusy(true); setError(""); setSent("");
    try {
      await api("/portal/repeats", { method: "POST", body: JSON.stringify({ visit_id: m.visit_id, medicine: m.medicine, note }) }, token);
      setSent(`We asked the doctor for more ${m.medicine}. We'll let you know when there is an answer.`);
      setAsking(""); setNote(""); load();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const many = new Set((data?.medicines ?? []).map((m) => m.patient_id)).size > 1;
  return (
    <>
      <section className="card">
        <h2>Repeat prescriptions</h2>
        <p className="muted">These are your medicines of the past year. Choose one to ask for more. A doctor looks at every request, usually within a working day.
          If you feel worse, please book a visit instead.</p>
        {error && <p className="alert" role="alert">{error}</p>}
        {sent && <p className="ok" role="status">{sent}</p>}
        {!data && !error && <p className="muted">Loading…</p>}
        {data?.medicines.length === 0 && <p className="muted">Nothing here yet. Medicines the doctor prescribes for you appear after the visit.</p>}
        {data?.medicines.map((m) => {
          const key = m.visit_id + m.medicine;
          return (
            <div key={key} className="rx">
              <div className="task-head">
                <div><strong>{m.line}</strong>{many && ` · ${m.patient_name}`}
                  <div className="muted">{m.doctor_name}, {formatDate(m.prescribed_on)}. {repeatsLeft(m.repeats_left)}.</div></div>
                {m.asked ? <span className="pill s-pending">Waiting for the doctor</span>
                  : asking !== key && <button className="small secondary" aria-label={`Ask for more ${m.medicine}`} onClick={() => { setAsking(key); setNote(""); setSent(""); }}>Ask for more</button>}
              </div>
              {asking === key && !m.asked && (
                <form onSubmit={(e) => { e.preventDefault(); ask(m); }}>
                  {m.repeats_left === 0 && <p className="notice" style={{ margin: "0.6rem 0 0" }}>No repeats are left, so the doctor may ask to see you first.</p>}
                  <label htmlFor="repeat-note">Anything the doctor should know? (optional)</label>
                  <textarea id="repeat-note" maxLength={500} rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="I have five days of tablets left." />
                  <p className="buttons" style={{ marginBottom: 0 }}><button type="submit" disabled={busy}>Send to the doctor</button>
                    <button type="button" className="secondary" onClick={() => setAsking("")}>Cancel</button></p>
                </form>
              )}
            </div>
          );
        })}
      </section>
      {!!data?.requests.length && (
        <section className="card">
          <h2>What you asked for</h2>
          {data.requests.map((r) => (
            <div key={r.id} className="rx">
              <div className="task-head"><div><strong>{r.medicine}</strong>{many && ` · ${r.patient_name}`}
                <div className="muted">Asked on {formatDate(r.asked_at)}{r.decided_at && `, answered on ${formatDate(r.decided_at)}`}</div></div>
                <span className={`pill ${STATUS[r.status].pill}`}>{STATUS[r.status].text}</span></div>
              {r.message && <p style={{ margin: "0.4rem 0 0", whiteSpace: "pre-wrap" }}>The doctor says: {r.message}</p>}
              {r.new_visit_id && <p style={{ margin: "0.5rem 0 0" }}><button className="small secondary" onClick={() => onOpenVisit(r.new_visit_id!)}>See the prescription</button></p>}
              {r.status === "visit" && <p style={{ margin: "0.5rem 0 0" }}><button className="small" onClick={onBook}>Book a visit</button></p>}
            </div>
          ))}
        </section>
      )}
    </>
  );
}
