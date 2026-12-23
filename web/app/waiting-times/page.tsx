"use client";

import { useEffect, useState } from "react";
import StaffNav from "../StaffNav";
import { TIME_ZONE, api } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";
import type { WaitRow, WaitingReport } from "@/lib/visitFlow";

const day = (ago: number) => new Date(Date.now() - ago * 86400000).toLocaleDateString("en-CA", { timeZone: TIME_ZONE });
const min = (n: number | null) => (n == null ? "–" : `${n} min`);

export default function WaitingTimes() {
  const me = useStaff();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [r, setR] = useState<WaitingReport | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { setFrom(day(6)); setTo(day(0)); }, []);
  useEffect(() => {
    if (!me || !from || !to) return;
    let current = true;
    setError("");
    api<WaitingReport>(`/reports/waiting?from=${from}&to=${to}`).then((x) => { if (current) setR(x); })
      .catch((e) => { if (current) { setR(null); setError(e.message); } });
    return () => { current = false; };
  }, [me, from, to]);
  const none = r && !r.nurse.visits && !r.doctor.visits;
  return (
    <>
      <StaffNav me={me} />
      <main>
        <h1>Waiting times</h1>
        <p className="muted">From check-in until the patient was called in. A patient who comes early waits longer.</p>
        <div className="row" style={{ maxWidth: 420, marginBottom: "1rem" }}>
          <div><label htmlFor="from">From</label><input id="from" type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></div>
          <div><label htmlFor="to">To</label><input id="to" type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} /></div>
        </div>
        {error && <p className="alert" role="alert">{error}</p>}
        {none && <div className="card"><p style={{ margin: 0 }}>No waiting times were kept in this period. They are kept from the day this page was added.</p></div>}
        {r && !none && (<>
          <div className="grid" style={{ marginBottom: "1rem" }}>
            {([["Average wait for the nurse", r.nurse.average_minutes], ["Longest wait for the nurse", r.nurse.longest_minutes],
              ["Average wait for the doctor", r.doctor.average_minutes], ["Longest wait for the doctor", r.doctor.longest_minutes]] as const)
              .map(([label, n]) => <div className="card" key={label} style={{ marginBottom: 0 }}><div className="stat">{min(n)}</div><span className="muted">{label}</span></div>)}
          </div>
          <Table title="By doctor" first="Doctor" rows={r.by_doctor} />
          <Table title="By the hour patients arrived" first="Arrived from" rows={r.by_hour} />
        </>)}
      </main>
    </>
  );
}

function Table({ title, first, rows }: { title: string; first: string; rows: WaitRow[] }) {
  return (
    <section className="card">
      <h2>{title}</h2>
      <div className="table-wrap"><table>
        <thead><tr><th>{first}</th><th className="num">Nurse, average</th><th className="num">Nurse, longest</th>
          <th className="num">Doctor, average</th><th className="num">Doctor, longest</th><th className="num">Seen by a doctor</th></tr></thead>
        <tbody>{rows.map((x) => (
          <tr key={x.name}><td>{x.name}</td><td className="num">{min(x.nurse.average_minutes)}</td><td className="num">{min(x.nurse.longest_minutes)}</td>
            <td className="num">{min(x.doctor.average_minutes)}</td><td className="num">{min(x.doctor.longest_minutes)}</td><td className="num">{x.doctor.visits}</td></tr>))}</tbody>
      </table></div>
    </section>
  );
}
