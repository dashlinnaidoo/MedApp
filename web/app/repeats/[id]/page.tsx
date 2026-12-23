"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import StaffNav from "../../StaffNav";
import { api, formatDate, formatDay, formatWhen } from "@/lib/api";
import { repeatsLeft, type RepeatRequest } from "@/lib/afterVisit";
import { useStaff } from "@/lib/useStaff";

const DECIDED = { approved: "Approved", declined: "Declined", visit: "Asked the patient to come in", requested: "" };

/** One repeat request, with what the doctor needs to decide on it. */
export default function RepeatPage() {
  const { id } = useParams<{ id: string }>();
  const me = useStaff();
  const [r, setR] = useState<RepeatRequest | null>(null);
  const [mode, setMode] = useState<"" | "decline" | "ask-visit">("");
  const [message, setMessage] = useState("");
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(() => { api<RepeatRequest>(`/repeats/${id}`).then(setR).catch((e) => setError(e.message)); }, [id]);
  useEffect(() => { if (me) load(); }, [me, load]);

  async function decide(what: "approve" | "decline" | "ask-visit") {
    setBusy(true); setError("");
    try {
      setR(await api<RepeatRequest>(`/repeats/${id}/${what}`, { method: "POST", body: JSON.stringify(what === "approve" ? { confirm: sure } : { message }) }));
      setMode("");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const doctor = me?.role === "doctor";
  return (
    <>
      <StaffNav me={me} />
      <main>
        <h1>Repeat prescription</h1>
        {error && <p className="alert" role="alert">{error}</p>}
        {!r && !error && <p className="muted">Loading…</p>}
        {r && (<>
          {r.allergies.length > 0 && <p className="alert"><strong>Allergies:</strong> {r.allergies.join(", ")}</p>}
          <section className="card">
            <h2><Link href={`/patients/${r.patient_id}`}>{r.patient_name}</Link></h2>
            <p className="muted">Born {formatDay(r.date_of_birth)}.{r.chronic_conditions.length > 0 && ` Chronic conditions: ${r.chronic_conditions.join(", ")}.`}</p>
            <p style={{ fontSize: "1.2rem", margin: 0 }}><strong>{r.line}</strong></p>
            {r.instructions && <p style={{ margin: 0 }}>{r.instructions}</p>}
            <p className="muted">Prescribed by {r.prescribed_by} on {formatDate(r.prescribed_on)}. {repeatsLeft(r.repeats_left)}.</p>
            <p>{r.asked_by_name} asked on {formatWhen(r.asked_at)}{r.note ? ":" : "."}</p>
            {r.note && <p className="notice" style={{ whiteSpace: "pre-wrap" }}>{r.note}</p>}
            {r.status !== "requested" && (<>
              <p className="ok" role="status">{DECIDED[r.status]} by {r.decided_by_name}{r.decided_at && `, ${formatWhen(r.decided_at)}`}. The patient has been told.</p>
              {r.message && <p>Message to the patient: {r.message}</p>}
              {r.new_visit_id && <p><Link href={`/print/${r.new_visit_id}`}>Print the new prescription</Link></p>}
              <p><Link href="/tasks">Back to tasks</Link></p>
            </>)}
            {r.status === "requested" && !doctor && <p className="muted">A doctor approves or declines this.</p>}
            {r.status === "requested" && doctor && mode === "" && (<>
              {r.warnings.map((w) => <p key={w} className="alert">{w}</p>)}
              {r.warnings.length > 0 && <label style={{ fontWeight: 400 }}><input type="checkbox" className="tick" checked={sure} onChange={(e) => setSure(e.target.checked)} />
                I have checked this and want to prescribe it again</label>}
              <p className="buttons">
                <button disabled={busy || (r.warnings.length > 0 && !sure)} onClick={() => decide("approve")}>Approve and sign</button>
                <button className="secondary" disabled={busy} onClick={() => { setMode("ask-visit"); setMessage(""); }}>Ask the patient to come in</button>
                <button className="secondary" disabled={busy} onClick={() => { setMode("decline"); setMessage(""); }}>Decline</button></p>
              <p className="muted" style={{ marginBottom: 0 }}>Approving makes a new prescription in your name, dated today, for the same medicine. It uses one repeat.</p>
            </>)}
            {mode !== "" && (
              <form onSubmit={(e) => { e.preventDefault(); decide(mode); }}>
                <label htmlFor="repeat-message">Message to the patient{mode === "ask-visit" && " (optional)"}</label>
                <textarea id="repeat-message" maxLength={500} required={mode === "decline"} value={message} onChange={(e) => setMessage(e.target.value)}
                  placeholder={mode === "decline" ? "Say why, and what they should do instead." : "The doctor would like to see you before repeating this medicine. Please book a visit."} />
                <p className="muted" style={{ margin: "0.3rem 0 0" }}>They read this after they sign in. The notification on their phone only says there is an answer.</p>
                <p className="buttons"><button type="submit" disabled={busy}>{mode === "decline" ? "Decline and tell the patient" : "Ask them to come in"}</button>
                  <button type="button" className="secondary" onClick={() => setMode("")}>Back</button></p>
              </form>
            )}
          </section>
          <section className="card">
            <h2>Recent visits</h2>
            <ul className="history">
              {r.history.map((v, i) => (
                <li key={i}><strong>{formatDate(v.seen_on)}</strong> · {v.doctor_name}{v.repeat && " · repeat, not seen"}
                  {v.diagnoses.length > 0 && <div>{v.diagnoses.join("; ")}</div>}
                  {v.medicines.length > 0 && <div className="muted">{v.medicines.join("; ")}</div>}</li>
              ))}
            </ul>
          </section>
        </>)}
      </main>
    </>
  );
}
