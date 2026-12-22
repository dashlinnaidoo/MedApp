"use client";

import { useCallback, useEffect, useState } from "react";
import Pill from "./Pill";
import { TIME_ZONE, api, formatDate, formatTime, formatWhen, rands, type Appointment, type Practitioner } from "@/lib/api";
import { waitingFor, type PortalVisitType, type Prep, type WaitlistEntry } from "@/lib/beforeVisit";

const CHANGEABLE = ["booked", "confirmed"];

/** What the practice lets patients book. Practices that set nothing up get the usual list. */
export function useVisitTypes(token: string, usual: string[]): PortalVisitType[] {
  const [types, setTypes] = useState<PortalVisitType[]>([]);
  useEffect(() => { api<PortalVisitType[]>("/portal/visit-types", {}, token).then(setTypes).catch(() => {}); }, [token]);
  return types.length ? types : usual.map((name) => ({ name, minutes: 0, price_cents: null }));
}

/** "30 minutes, R 450.00" */
export function aboutType(t?: PortalVisitType) {
  return [t?.minutes ? `${t.minutes} minutes` : "", t?.price_cents != null ? rands(t.price_cents) : ""].filter(Boolean).join(", ");
}

/** The coming visits, each with what the patient can do about it. */
export function ComingUp({ visits, token, onChanged, onPrepare }: {
  visits: Appointment[]; token: string; onChanged: () => void; onPrepare: (a: Appointment) => void;
}) {
  const [asking, setAsking] = useState<{ id: string; what: "cancel" | "move" } | null>(null);
  const [ready, setReady] = useState<Record<string, boolean>>({});
  const [error, setError] = useState("");
  const ids = visits.filter((a) => CHANGEABLE.includes(a.status)).map((a) => a.id).join(",");
  useEffect(() => {
    for (const id of ids ? ids.split(",") : []) {
      api<Prep>(`/portal/appointments/${id}/prep`, {}, token).then((p) => setReady((r) => ({ ...r, [id]: p.all_done }))).catch(() => {});
    }
  }, [ids, token]);

  async function send(a: Appointment, what: "confirm" | "cancel") {
    setError("");
    try { await api(`/portal/appointments/${a.id}/${what}`, { method: "POST" }, token); setAsking(null); }
    catch (e) { setError((e as Error).message); }
    onChanged();
  }

  return (
    <section className="card">
      <h2>Coming up</h2>
      {error && <p className="alert" role="alert">{error}</p>}
      {visits.map((a) => {
        const open = asking?.id === a.id ? asking.what : null;
        return (
          <div key={a.id} className="rx">
            <div className="step-head">
              <strong>{formatDate(a.starts_at)} at {formatTime(a.starts_at)}</strong><Pill s={a.status} />
            </div>
            <p className="muted" style={{ margin: "0.1rem 0 0.6rem" }}>{a.patient_name}, {a.consultation_type}{a.practitioner_name && ` with ${a.practitioner_name}`}</p>
            {CHANGEABLE.includes(a.status) && !open && (
              <div className="buttons">
                {a.status === "booked" && <button className="small" onClick={() => send(a, "confirm")}>I&apos;m coming</button>}
                {ready[a.id] === false && <button className="small secondary" onClick={() => onPrepare(a)}>Get ready</button>}
                {ready[a.id] && <button className="small secondary" onClick={() => onPrepare(a)}>See what you filled in</button>}
                <button className="small secondary" onClick={() => { setError(""); setAsking({ id: a.id, what: "move" }); }}>Move</button>
                <button className="small secondary" onClick={() => { setError(""); setAsking({ id: a.id, what: "cancel" }); }}>Cancel</button>
              </div>
            )}
            {open === "cancel" && (
              <div className="buttons">
                <span>Cancel this visit?</span>
                <button className="small danger" onClick={() => send(a, "cancel")}>Yes, cancel</button>
                <button className="small secondary" onClick={() => setAsking(null)}>No, keep it</button>
              </div>
            )}
            {open === "move" && <MoveVisit appt={a} token={token} onDone={(moved) => { setAsking(null); if (moved) onChanged(); }} />}
          </div>
        );
      })}
    </section>
  );
}

const dayKey = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: TIME_ZONE });
const dayLabel = (d: string) => new Date(`${d}T12:00:00`).toLocaleDateString("en-ZA", { weekday: "short", day: "numeric", month: "short" });

/** Pick another time. The booking stays where it is until the new time is theirs. */
function MoveVisit({ appt, token, onDone }: { appt: Appointment; token: string; onDone: (moved: boolean) => void }) {
  const days = Array.from({ length: 21 }, (_, i) => dayKey(new Date(Date.now() + i * 86_400_000)));
  const now = dayKey(new Date(appt.starts_at));
  const [doctors, setDoctors] = useState<Practitioner[]>([]);
  const [doctorId, setDoctorId] = useState(appt.practitioner_id ?? "");
  const [day, setDay] = useState(days.includes(now) ? now : days[1]);
  const [slots, setSlots] = useState<string[] | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [tries, setTries] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Practitioner[]>("/portal/practitioners", {}, token).then((d) => { setDoctors(d); setDoctorId((id) => id || d[0]?.id || ""); }).catch((e) => setError(e.message));
  }, [token]);
  useEffect(() => {
    if (!doctorId) return;
    let current = true;
    setSlots(null); setPicked(null);
    api<string[]>(`/portal/availability?practitioner_id=${doctorId}&day=${day}&moving=${appt.id}`, {}, token)
      .then((s) => { if (current) setSlots(s.filter((x) => !(doctorId === appt.practitioner_id && Date.parse(x) === Date.parse(appt.starts_at)))); })
      .catch(() => { if (current) setSlots([]); });
    return () => { current = false; };
  }, [appt.id, appt.practitioner_id, appt.starts_at, token, doctorId, day, tries]);

  async function move() {
    setBusy(true); setError("");
    try {
      await api(`/portal/appointments/${appt.id}/move`, { method: "POST", body: JSON.stringify({ starts_at: picked, practitioner_id: doctorId }) }, token);
      onDone(true);
    } catch (e) { setError((e as Error).message); setTries((n) => n + 1); }
    setBusy(false);
  }
  return (
    <div>
      <div className="row">
        <div><label htmlFor="move-doc">Doctor</label>
          <select id="move-doc" value={doctorId} onChange={(e) => setDoctorId(e.target.value)}>
            {doctors.map((d) => <option key={d.id} value={d.id}>{d.full_name}</option>)}
          </select></div>
        <div><label htmlFor="move-day">New day</label>
          <select id="move-day" value={day} onChange={(e) => setDay(e.target.value)}>
            {days.map((d) => <option key={d} value={d}>{dayLabel(d)}</option>)}
          </select></div>
      </div>
      <h3>New time</h3>
      {slots === null && <p className="muted">Checking open times…</p>}
      {slots?.length === 0 && <p className="muted">No open times on this day. Try another day or doctor.</p>}
      <div className="slots">
        {slots?.map((x) => <button key={x} type="button" aria-pressed={picked === x} className={picked === x ? "small" : "small secondary"} onClick={() => setPicked(x)}>{formatTime(x)}</button>)}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <p className="buttons" style={{ marginBottom: 0 }}>
        {picked && <button className="small" disabled={busy} onClick={move}>{busy ? "Moving…" : `Move to ${dayLabel(day)} at ${formatTime(picked)}`}</button>}
        <button className="small secondary" onClick={() => onDone(false)}>Keep it where it is</button>
      </p>
    </div>
  );
}

/** Where this family is waiting for an earlier time. An offered time can be taken here. */
export function MyWaitlist({ token, onBooked }: { token: string; onBooked: () => void }) {
  const [rows, setRows] = useState<WaitlistEntry[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const load = useCallback(() => api<WaitlistEntry[]>("/portal/waitlist", {}, token).then(setRows).catch(() => {}), [token]);
  useEffect(() => { load(); }, [load]);
  // Offers last 30 minutes, so look for new ones while somebody is waiting.
  const waiting = rows.length > 0;
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(load, 30_000);
    return () => clearInterval(t);
  }, [waiting, load]);

  async function run(path: string, done: string) {
    setError(""); setMessage("");
    try { await api(path, { method: "POST" }, token); setMessage(done); if (path.includes("/accept")) onBooked(); }
    catch (e) { setError((e as Error).message); }
    load();
  }
  if (!rows.length && !error && !message) return null;
  return (
    <section className="card">
      <h2>Waiting for an earlier time</h2>
      {error && <p className="alert" role="alert">{error}</p>}
      {message && <p className="ok" role="status">{message}</p>}
      {rows.map((e) => (
        <div key={e.id} className="rx">
          <strong>{e.patient_name}</strong><div className="muted">{waitingFor(e)}</div>
          {e.offer ? (
            <div className="notice" style={{ margin: "0.6rem 0 0" }}>
              <p style={{ marginTop: 0 }}>A time opened up: <strong>{formatWhen(e.offer.starts_at)} with {e.offer.practitioner_name}</strong>.
                Take it before {formatTime(e.offer.expires_at)}, or we ask the next person.</p>
              <div className="buttons">
                <button className="small" onClick={() => run(`/portal/waitlist/offers/${e.offer!.id}/accept?source=patient_web`, "Booked. You can see it under Coming up.")}>Yes, book it</button>
                <button className="small secondary" onClick={() => run(`/portal/waitlist/offers/${e.offer!.id}/decline`, "Thank you. We'll keep looking for another time.")}>No, thank you</button>
              </div>
            </div>
          ) : (
            <p style={{ margin: "0.5rem 0 0" }}><button className="small secondary" onClick={() => run(`/portal/waitlist/${e.id}/cancel`, "You're off the waiting list.")}>Stop waiting</button></p>
          )}
        </div>
      ))}
    </section>
  );
}
