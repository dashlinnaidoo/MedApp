"use client";

import { useCallback, useEffect, useState } from "react";
import { TIME_ZONE, api, formatTime, formatWhen, type Appointment, type Patient, type Practitioner } from "@/lib/api";
import { PARTS, waitingFor, type PartOfDay, type WaitlistEntry } from "@/lib/beforeVisit";
import { useLive } from "@/lib/useLive";

const dayFrom = (n: number) => new Date(Date.now() + n * 86_400_000).toLocaleDateString("en-CA", { timeZone: TIME_ZONE });

/** Asks which days and doctor suit, then puts the patient on the waiting list. */
export function JoinWaitlist({ path, token, who, doctors, doctorId, visitType, onJoined }: {
  path: string; token?: string; who: Record<string, string>; doctors: Practitioner[]; doctorId: string; visitType: string;
  onJoined?: (e: WaitlistEntry) => void;
}) {
  const [doctor, setDoctor] = useState(doctorId);
  const [from, setFrom] = useState(dayFrom(0));
  const [to, setTo] = useState(dayFrom(7));
  const [part, setPart] = useState<PartOfDay>("any");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const [error, setError] = useState("");
  // Follow the choices made above on the page.
  useEffect(() => { setDoctor(doctorId); }, [doctorId]);

  async function join(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError(""); setDone("");
    try {
      const entry = await api<WaitlistEntry>(path, { method: "POST", body: JSON.stringify({
        ...who, practitioner_id: doctor || null, from_day: from, to_day: to, part_of_day: part, visit_type: visitType }) }, token);
      setDone(`${entry.patient_name} is on the waiting list for ${waitingFor(entry)}.`);
      onJoined?.(entry);
    } catch (err) { setError((err as Error).message); }
    setBusy(false);
  }
  return (
    <form onSubmit={join}>
      <div className="row">
        <div><label htmlFor="wait-doc">Doctor</label>
          <select id="wait-doc" value={doctor} onChange={(e) => setDoctor(e.target.value)}>
            <option value="">Any doctor</option>
            {doctors.map((d) => <option key={d.id} value={d.id}>{d.full_name}</option>)}
          </select></div>
        <div><label htmlFor="wait-from">From</label>
          <input id="wait-from" type="date" required min={dayFrom(0)} value={from} onChange={(e) => setFrom(e.target.value)} /></div>
        <div><label htmlFor="wait-to">Until</label>
          <input id="wait-to" type="date" required min={from} value={to} onChange={(e) => setTo(e.target.value)} /></div>
        <div><label htmlFor="wait-part">Time of day</label>
          <select id="wait-part" value={part} onChange={(e) => setPart(e.target.value as PartOfDay)}>
            {PARTS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
          </select></div>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {done && <p className="ok" role="status">{done}</p>}
      <p style={{ marginBottom: 0 }}><button type="submit" className="secondary" disabled={busy}>{busy ? "Saving…" : "Join the waiting list"}</button></p>
    </form>
  );
}

/** Everyone waiting for an earlier time, and who has been offered one. Reception answers for people who phone. */
export default function WaitingList({ patient, doctors, doctorId, visitType, onBooked }: {
  patient: Patient | null; doctors: Practitioner[]; doctorId: string; visitType: string; onBooked: (a: Appointment) => void;
}) {
  const [rows, setRows] = useState<WaitlistEntry[] | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => { api<WaitlistEntry[]>("/waitlist").then(setRows).catch((e) => setError(e.message)); }, []);
  useEffect(() => { load(); }, [load]);
  useLive((e) => { if (e.type === "waitlist.changed") load(); });

  async function run(path: string, then?: (r: unknown) => void) {
    setError("");
    try { const r = await api(path, { method: "POST" }); then?.(r); } catch (e) { setError((e as Error).message); }
    load();
  }

  return (
    <section className="card">
      <h2>Waiting list</h2>
      <p className="muted">When a booking is cancelled or moved, the time is offered to the first person here it suits. They have 30 minutes
        to take it, then the next person is asked.</p>
      {patient && (
        <div className="scan-box" style={{ marginBottom: "0.75rem" }}>
          <strong>Add {patient.first_name} {patient.last_name}</strong>
          <JoinWaitlist path="/waitlist" who={{ patient_id: patient.id }} doctors={doctors} doctorId={doctorId} visitType={visitType} onJoined={load} />
        </div>
      )}
      {error && <p className="alert" role="alert">{error}</p>}
      {rows?.length === 0 && <p className="muted">Nobody is waiting.</p>}
      {rows?.map((e) => (
        <div key={e.id} className="rx">
          <div className="task-head">
            <div><strong>{e.patient_name}</strong>{e.patient_mobile && <span className="muted"> {e.patient_mobile}</span>}
              <div className="muted">{e.visit_type ? `${e.visit_type}: ` : ""}{waitingFor(e)}</div>
              {e.offer && <div><span className="pill s-pending">Offered</span> {formatWhen(e.offer.starts_at)} with {e.offer.practitioner_name}, until {formatTime(e.offer.expires_at)}</div>}
            </div>
            <div className="buttons">
              {e.offer && <>
                <button className="small" onClick={() => run(`/waitlist/offers/${e.offer!.id}/accept`, (a) => onBooked(a as Appointment))}>They take it</button>
                <button className="small secondary" onClick={() => run(`/waitlist/offers/${e.offer!.id}/decline`)}>They don&apos;t want it</button>
              </>}
              <button className="small secondary" onClick={() => run(`/waitlist/${e.id}/cancel`)}>Take off the list</button>
            </div>
          </div>
        </div>
      ))}
    </section>
  );
}
