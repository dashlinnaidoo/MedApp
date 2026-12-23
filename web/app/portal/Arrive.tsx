"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, PRACTICE_ID, api, formatTime } from "@/lib/api";
import { placeWords, type Arrival, type WaitingNow } from "@/lib/visitFlow";

/** The patient scanned the poster and is signed in: check them in, or ask which visit. */
export function Arrive({ code, token, onExpired, onChanged, onDone }: {
  code: string; token: string; onExpired: () => void; onChanged: () => void; onDone: () => void;
}) {
  const [arrival, setArrival] = useState<Arrival | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const started = useRef(false);

  const checkIn = useCallback(async (appointmentId?: string) => {
    setBusy(true); setError("");
    try {
      setArrival(await api<Arrival>("/portal/arrive", { method: "POST", body: JSON.stringify({ code, appointment_id: appointmentId ?? null }) }, token));
      onChanged();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onExpired();
      else setError((e as Error).message);
    } finally { setBusy(false); }
  }, [code, token, onExpired, onChanged]);
  useEffect(() => { if (!started.current) { started.current = true; checkIn(); } }, [checkIn]);

  const v = arrival?.visits[0];
  return (
    <section className="card" aria-live="polite">
      {!arrival && !error && <p>Checking you in…</p>}
      {error && <p className="alert" role="alert">{error}</p>}
      {arrival?.state === "choose" && (<>
        <h2>Which visit are you here for?</h2>
        {arrival.visits.map((x) => (
          <div key={x.appointment_id} className="pick-row">
            <span><strong>{x.patient_name}</strong> at {formatTime(x.starts_at)}<br />
              <span className="muted">{x.consultation_type}{x.practitioner_name && ` with ${x.practitioner_name}`}</span></span>
            {x.here ? <span className="pill s-completed">Checked in</span>
              : <button disabled={busy} onClick={() => checkIn(x.appointment_id)}>Check in</button>}
          </div>
        ))}
      </>)}
      {v && arrival.state !== "choose" && (
        <p className="ok" style={{ fontSize: "1.2rem", margin: 0 }}>
          {arrival.state === "checked_in" ? `${v.patient_name} is checked in for ${formatTime(v.starts_at)}. Please take a seat.`
            : `${v.patient_name} is already checked in for ${formatTime(v.starts_at)}.`}</p>
      )}
      {(arrival || error) && <p style={{ marginBottom: 0 }}><button className="small secondary" onClick={onDone}>Close</button></p>}
    </section>
  );
}

/** Scanned, but not signed in: signing in below checks them in, or the code from the booking message does. */
export function ArriveWithCode() {
  const [reference, setReference] = useState("");
  const [done, setDone] = useState<{ first_name: string; appointment_time: string; queue_position: number; estimated_wait_minutes: number } | null>(null);
  const [error, setError] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try { setDone(await api("/checkin", { method: "POST", body: JSON.stringify({ practice_id: PRACTICE_ID, reference }) }, null)); }
    catch (err) { setError((err as Error).message); }
  }
  return (
    <div className="arrive-bar">
      {done ? (
        <p className="ok" role="status" style={{ fontSize: "1.2rem", margin: 0 }}>Thank you, {done.first_name}. You are checked in for {formatTime(done.appointment_time)}.{" "}
          {placeWords({ place: done.queue_position, minutes: done.estimated_wait_minutes })} Please take a seat.</p>
      ) : (
        <form onSubmit={submit}>
          <h2>Welcome. Sign in below to check in.</h2>
          <label htmlFor="arrive-code">Or type the check-in code from your booking message</label>
          <div className="row"><input id="arrive-code" required maxLength={8} autoCapitalize="characters" autoComplete="off" placeholder="e.g. K7M2QX"
            value={reference} onChange={(e) => setReference(e.target.value)} />
            <button style={{ flex: "0 0 auto" }}>Check in</button></div>
          {error && <p className="error" role="alert">{error}</p>}
        </form>
      )}
    </div>
  );
}

/** "You are number 2 in line. The wait is about 15 minutes." Kept up to date while the page is open. */
export function MyPlace({ appointmentId, status, token }: { appointmentId: string; status: string; token: string }) {
  const [w, setW] = useState<WaitingNow | null>(null);
  useEffect(() => {
    let current = true;
    const load = () => api<WaitingNow[]>("/portal/waiting", {}, token)
      .then((r) => { if (current) setW(r.find((x) => x.appointment_id === appointmentId) ?? null); }).catch(() => {});
    load();
    const t = setInterval(load, 20_000);
    return () => { current = false; clearInterval(t); };
  }, [appointmentId, status, token]);
  if (!w || w.status === "with_nurse") return null;
  return <p role="status">{placeWords(w)}</p>;
}
