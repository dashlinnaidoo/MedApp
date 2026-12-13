"use client";

import { useEffect, useState } from "react";
import { PRACTICE_ID, api, formatTime, type Appointment } from "@/lib/api";

/** Patient web portal: the same features as the mobile app, for patients
 *  who don't want to install it or who use a family member's device. */
const KEY = "mediflow.patientToken";

export default function Portal() {
  const [token, setTok] = useState<string | null>(null);
  const [mobile, setMobile] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [when, setWhen] = useState("");
  const [error, setError] = useState("");

  useEffect(() => { setTok(sessionStorage.getItem(KEY)); }, []);
  useEffect(() => { if (token) refresh(token); }, [token]);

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

  async function book(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await api("/portal/appointments?source=patient_web", {
        method: "POST", body: JSON.stringify({ starts_at: new Date(when).toISOString() }),
      }, token);
      setWhen("");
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
            {new Date(a.starts_at).toLocaleDateString("en-ZA")} {formatTime(a.starts_at)}: {a.consultation_type}{" "}
            <span className="pill">{a.status}</span> Code <code>{a.reference}</code>{" "}
            {(a.status === "booked" || a.status === "confirmed") &&
              <button className="secondary" onClick={() => cancel(a.id)}>Cancel</button>}
          </p>
        ))}
      </div>
      <form className="card" onSubmit={book}>
        <label htmlFor="w">Book a new appointment</label>
        <input id="w" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} required />
        {error && <p className="error">{error}</p>}
        <p><button type="submit">Book</button></p>
      </form>
    </main>
  );
}
