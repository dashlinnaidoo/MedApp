"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import StaffNav from "../StaffNav";
import { API_URL, api, formatTime, getToken, type Appointment, type QueueEntry } from "@/lib/api";

const NEXT_STEP: Record<string, { label: string; status: string } | undefined> = {
  booked: { label: "Check in", status: "checked_in" },
  confirmed: { label: "Check in", status: "checked_in" },
  checked_in: { label: "To nurse", status: "with_nurse" },
  with_nurse: { label: "To doctor", status: "with_doctor" },
  with_doctor: { label: "Complete", status: "completed" },
};

export default function ReceptionDashboard() {
  const router = useRouter();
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
      if (!getToken()) router.push("/");
      else setError((err as Error).message);
    }
  }, [router]);

  useEffect(() => {
    const token = getToken();
    if (!token) { router.push("/"); return; }
    load();
    // Live updates: anything that changes the queue triggers a refresh.
    const ws = new WebSocket(`${API_URL.replace(/^http/, "ws")}/ws/queue?token=${token}`);
    ws.onmessage = () => load();
    const ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25_000);
    return () => { clearInterval(ping); ws.close(); };
  }, [load, router]);

  async function advance(a: Appointment, status: string) {
    await api(`/appointments/${a.id}/status`, { method: "PATCH", body: JSON.stringify({ status }) });
    load();
  }

  const count = (s: string) => appointments.filter((a) => a.status === s).length;

  return (
    <>
      <StaffNav />
      <main>
        <h1>Today</h1>
        {error && <p className="error">{error}</p>}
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
              <thead><tr><th>#</th><th>Patient</th><th>Status</th><th>Est. wait</th></tr></thead>
              <tbody>
                {queue.map((q, i) => (
                  <tr key={q.appointment.id}>
                    <td>{i + 1}</td>
                    <td>{q.patient_name}</td>
                    <td><span className="pill">{q.appointment.status.replace("_", " ")}</span></td>
                    <td>{q.estimated_wait_minutes} min</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="card">
          <h2>Appointments</h2>
          <table>
            <thead><tr><th>Time</th><th>Type</th><th>Ref</th><th>Booked via</th><th>Status</th><th /></tr></thead>
            <tbody>
              {appointments.map((a) => {
                const next = NEXT_STEP[a.status];
                return (
                  <tr key={a.id}>
                    <td>{formatTime(a.starts_at)}</td>
                    <td>{a.consultation_type}</td>
                    <td><code>{a.reference}</code></td>
                    <td className="muted">{a.source.replace("_", " ")}</td>
                    <td><span className="pill">{a.status.replace("_", " ")}</span></td>
                    <td>{next && <button onClick={() => advance(a, next.status)}>{next.label}</button>}</td>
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
