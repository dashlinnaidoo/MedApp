"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import StaffNav from "../StaffNav";
import { API_URL, api, formatTime, getToken, label, type Appointment, type QueueEntry } from "@/lib/api";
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
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h1 style={{ flex: "1 1 auto" }}>Today</h1>
          <Link href="/book" style={{ flex: "0 0 auto" }}><button>Book / walk-in</button></Link>
        </div>
        {error && <p className="alert">{error}</p>}
        <div className="grid">
          <div className="card"><div className="stat">{appointments.length}</div>Booked</div>
          <div className="card"><div className="stat">{queue.length}</div>Waiting</div>
          <div className="card"><div className="stat">{count("with_doctor")}</div>In consultation</div>
          <div className="card"><div className="stat">{count("completed")}</div>Completed</div>
        </div>

        <section className="card">
          <h2>Waiting room</h2>
          {queue.length === 0 ? <p className="muted">Nobody waiting.</p> : (
            <table>
              <thead><tr><th>#</th><th>Patient</th><th>Status</th><th>Est. wait</th><th /></tr></thead>
              <tbody>
                {queue.map((q, i) => (
                  <tr key={q.appointment.id}>
                    <td>{i + 1}</td>
                    <td><Link href={`/patients/${q.appointment.patient_id}`}>{q.patient_name}</Link></td>
                    <td><span className="pill">{label(q.appointment.status)}</span></td>
                    <td>{q.estimated_wait_minutes} min</td>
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
          <h2>Appointments</h2>
          {appointments.length === 0 && <p className="muted">No appointments today.</p>}
          <table>
            <tbody>
              {appointments.map((a) => {
                const next = NEXT_STEP[a.status];
                return (
                  <tr key={a.id}>
                    <td>{formatTime(a.starts_at)}</td>
                    <td><Link href={`/patients/${a.patient_id}`}>{a.patient_name}</Link></td>
                    <td>{a.consultation_type}</td>
                    <td><code>{a.reference}</code></td>
                    <td className="muted">{label(a.source)}</td>
                    <td><span className="pill">{label(a.status)}</span></td>
                    <td className="row" style={{ gap: 4 }}>
                      {next && <button className="small" onClick={() => setStatus(a, next.status)}>{next.label}</button>}
                      {next && <button className="small secondary" onClick={() => setStatus(a, "no_show")}>No-show</button>}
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
