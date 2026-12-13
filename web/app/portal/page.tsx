"use client";

import { useEffect, useState } from "react";
import { PRACTICE_ID, api, formatDate, formatTime, rands, type Appointment, type Practitioner } from "@/lib/api";

/** Patient web portal: the same features as the mobile app, for patients
 *  who don't want to install it or who use a family member's device. */
const KEY = "mediflow.patientToken";

export default function Portal() {
  const [token, setTok] = useState<string | null>(null);
  const [mobile, setMobile] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [doctors, setDoctors] = useState<Practitioner[]>([]);
  const [doctorId, setDoctorId] = useState("");
  const [day, setDay] = useState(new Date(Date.now() + 86400000).toISOString().slice(0, 10));
  const [slots, setSlots] = useState<string[]>([]);
  const [balance, setBalance] = useState(0);
  const [error, setError] = useState("");

  useEffect(() => { setTok(sessionStorage.getItem(KEY)); }, []);
  useEffect(() => {
    if (!token) return;
    refresh(token);
    api<Practitioner[]>("/portal/practitioners", {}, token).then((d) => { setDoctors(d); if (d[0]) setDoctorId(d[0].id); });
    api<{ balance_cents: number }>("/portal/statement", {}, token).then((s) => setBalance(s.balance_cents));
  }, [token]);

  useEffect(() => {
    if (!token || !doctorId) return;
    api<string[]>(`/portal/availability?practitioner_id=${doctorId}&day=${day}`, {}, token)
      .then(setSlots).catch(() => setSlots([]));
  }, [token, doctorId, day, appts]);

  async function refresh(t: string) {
    try { setAppts(await api<Appointment[]>("/portal/appointments", {}, t)); }
    catch { sessionStorage.removeItem(KEY); setTok(null); }
  }

  async function requestCode(e: React.FormEvent) {
    e.preventDefault();
    await api("/portal/login/request-code", {
      method: "POST", body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile }),
    }, null);
    setSent(true);
  }

  async function verify(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const { access_token } = await api<{ access_token: string }>("/portal/login/verify", {
        method: "POST", body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile, code }),
      }, null);
      sessionStorage.setItem(KEY, access_token);
      setTok(access_token);
    } catch (err) { setError((err as Error).message); }
  }

  async function book(slot: string) {
    setError("");
    try {
      await api("/portal/appointments?source=patient_web", {
        method: "POST", body: JSON.stringify({ starts_at: slot, practitioner_id: doctorId }),
      }, token);
      refresh(token!);
    } catch (err) { setError((err as Error).message); }
  }

  async function cancel(id: string) {
    await api(`/portal/appointments/${id}/cancel`, { method: "POST" }, token);
    refresh(token!);
  }

  if (!token) {
    return (
      <main style={{ maxWidth: 460 }}>
        <h1>Patient portal</h1>
        {!sent ? (
          <form className="card" onSubmit={requestCode}>
            <label htmlFor="m">Your cellphone number</label>
            <input id="m" type="tel" value={mobile} onChange={(e) => setMobile(e.target.value)} required />
            <p><button type="submit">Send me a code</button></p>
          </form>
        ) : (
          <form className="card" onSubmit={verify}>
            <label htmlFor="c">Enter the 6-digit code we sent by SMS</label>
            <input id="c" inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} required />
            {error && <p className="error">{error}</p>}
            <p><button type="submit">Sign in</button></p>
          </form>
        )}
        <p className="muted">No cellphone? Phone or visit the practice and reception will book for you.</p>
      </main>
    );
  }

  return (
    <main style={{ maxWidth: 640 }}>
      <h1>My appointments</h1>
      <div className="card">
        {appts.length === 0 && <p className="muted">No appointments yet.</p>}
        {appts.map((a) => (
          <p key={a.id}>
            {formatDate(a.starts_at)} {formatTime(a.starts_at)}: {a.consultation_type}{" "}
            <span className="pill">{a.status}</span> Code <code>{a.reference}</code>{" "}
            {(a.status === "booked" || a.status === "confirmed") &&
              <button className="secondary" onClick={() => cancel(a.id)}>Cancel</button>}
          </p>
        ))}
      </div>
      <section className="card">
        <h2>Book a new appointment</h2>
        <div className="row">
          <div><label>Doctor</label>
            <select value={doctorId} onChange={(e) => setDoctorId(e.target.value)}>
              {doctors.map((d) => <option key={d.id} value={d.id}>{d.full_name}</option>)}
            </select></div>
          <div><label>Date</label><input type="date" value={day} onChange={(e) => setDay(e.target.value)} /></div>
        </div>
        {slots.length === 0 && <p className="muted">No open times on this day.</p>}
        <div className="slots" style={{ marginTop: "1rem" }}>
          {slots.map((s) => <button key={s} className="secondary" onClick={() => book(s)}>{formatTime(s)}</button>)}
        </div>
        {error && <p className="error">{error}</p>}
      </section>
      <section className="card">
        <h2>My account</h2>
        <p>Amount owing: <strong>{rands(balance)}</strong></p>
        <p className="muted">Pay at reception by card, cash or EFT. Online payment is coming soon.</p>
      </section>
    </main>
  );
}
