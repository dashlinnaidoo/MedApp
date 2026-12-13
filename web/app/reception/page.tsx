"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import Pill from "../Pill";
import StaffNav from "../StaffNav";
import { API_URL, TIME_ZONE, api, formatTime, getToken, label, type Appointment, type QueueEntry } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

const NEXT_STEP: Record<string, { label: string; status: string } | undefined> = {
  booked: { label: "Check in", status: "checked_in" },
  confirmed: { label: "Check in", status: "checked_in" },
};

export default function ReceptionDashboard() {
  const me = useStaff();
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [queue, setQueue] = useState<QueueEntry[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [a, q] = await Promise.all([
        api<Appointment[]>("/appointments"),
        api<QueueEntry[]>("/appointments/queue"),
      ]);
      setAppointments(a);
      setQueue(q);
    } catch (err) {
      setError((err as Error).message);
    }
  }, []);

  useEffect(() => {
    const token = getToken();
    if (!me || !token) return;
    load();
    // Live updates: any queue change on any screen refreshes this one.
    const ws = new WebSocket(`${API_URL.replace(/^http/, "ws")}/ws/queue?token=${token}`);
    ws.onmessage = () => load();
    const ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25_000);
    return () => { clearInterval(ping); ws.close(); };
  }, [load, me]);

  async function setStatus(a: Appointment, status: string) {
    await api(`/appointments/${a.id}/status`, { method: "PATCH", body: JSON.stringify({ status }) });
    load();
  }

  const clinician = me?.role === "doctor" || me?.role === "nurse";
  const count = (s: string) => appointments.filter((a) => a.status === s).length;

  return (
    <>
      <StaffNav me={me} />
      <main>
        <div className="page-head">
          <div>
            <h1>Today</h1>
            <p className="muted">{new Date().toLocaleDateString("en-ZA", { weekday: "long", day: "numeric", month: "long", timeZone: TIME_ZONE })}. Updates live as patients arrive.</p>
          </div>
          <Link href="/book"><button>Book or add a walk-in</button></Link>
        </div>
        {error && <p className="alert">{error}</p>}
        <div className="flow" aria-label="Patient flow">
          <div><b>{count("booked") + count("confirmed")}</b><span>Still to arrive</span></div>
          <div className="waiting"><b>{count("checked_in")}</b><span>Waiting</span></div>
          <div className="clin"><b>{count("with_nurse")}</b><span>With nurse</span></div>
          <div className="clin"><b>{count("with_doctor")}</b><span>With doctor</span></div>
          <div className="done"><b>{count("completed")}</b><span>Seen</span></div>
        </div>

        <section className="card">
          <h2>Waiting room</h2>
          {queue.length === 0 ? <p className="muted">Nobody waiting.</p> : (
            <table>
              <thead><tr><th>Order</th><th>Patient</th><th>Status</th><th>Expected wait</th><th /></tr></thead>
              <tbody>
                {queue.map((q, i) => (
                  <tr key={q.appointment.id} className={`stripe s-${q.appointment.status}`}>
                    <td>{i + 1}</td>
                    <td><Link href={`/patients/${q.appointment.patient_id}`}>{q.patient_name}</Link></td>
                    <td><Pill s={q.appointment.status} /></td>
                    <td>{q.estimated_wait_minutes === 0 ? "Next" : `About ${q.estimated_wait_minutes} min`}</td>
                    <td>{clinician && (
                      <Link href={`/consult/${q.appointment.id}`}>
                        <button className="small">{me?.role === "nurse" ? "Take vitals" : "Consult"}</button>
                      </Link>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="card">
          <h2>Day sheet</h2>
          {appointments.length === 0 && <p className="muted">No appointments today.</p>}
          <table>
            <thead><tr><th>Time</th><th>Patient</th><th>Visit</th><th>Check-in code</th><th>Booked via</th><th>Status</th><th /></tr></thead>
            <tbody>
              {appointments.map((a) => {
                const next = NEXT_STEP[a.status];
                return (
                  <tr key={a.id} className={`stripe s-${a.status}`}>
                    <td>{formatTime(a.starts_at)}</td>
                    <td><Link href={`/patients/${a.patient_id}`}>{a.patient_name}</Link></td>
                    <td>{a.consultation_type}</td>
                    <td><code>{a.reference}</code></td>
                    <td className="muted">{label(a.source)}</td>
                    <td><Pill s={a.status} /></td>
                    <td style={{ whiteSpace: "nowrap" }}>
                      {next && <button className="small" onClick={() => setStatus(a, next.status)}>{next.label}</button>}
                      {next && <button className="small secondary" style={{ marginLeft: 6 }} onClick={() => setStatus(a, "no_show")}>Didn&apos;t arrive</button>}
                      {clinician && ["checked_in", "with_nurse", "with_doctor"].includes(a.status) && (
                        <Link href={`/consult/${a.id}`}><button className="small">Open</button></Link>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      </main>
    </>
  );
}
