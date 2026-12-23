"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Blocker, StaffAppointment } from "@/lib/visitFlow";

/** A note for the nurse, who is told when the patient arrives. */
export function NursePrep({ appt, onSaved }: { appt: StaffAppointment; onSaved: () => void }) {
  const [text, setText] = useState(appt.nurse_prep ?? "");
  const [msg, setMsg] = useState("");
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setMsg("");
    try {
      await api(`/appointments/${appt.id}/nurse-prep`, { method: "PUT", body: JSON.stringify({ text }) });
      setMsg("Saved."); onSaved();
    } catch (err) { setMsg((err as Error).message); }
  }
  return (
    <form onSubmit={save} className="row" style={{ alignItems: "flex-end", padding: "0 0.4rem 0.75rem" }}>
      <div style={{ flex: "0 1 420px" }}><label htmlFor={`prep-${appt.id}`}>What should the nurse have ready?</label>
        <input id={`prep-${appt.id}`} maxLength={200} placeholder="e.g. Fasting glucose, dressing tray" value={text} onChange={(e) => setText(e.target.value)} /></div>
      <button className="small secondary" style={{ flex: "0 0 auto" }} disabled={text.trim() === (appt.nurse_prep ?? "")}>Save</button>
      {msg && <span role="status" className="muted">{msg}</span>}
    </form>
  );
}

/** Everything the patient is waiting for, each with the page where it is put right. */
export function HoldingUp({ appt }: { appt: StaffAppointment }) {
  const [rows, setRows] = useState<Blocker[]>([]);
  useEffect(() => {
    api<Blocker[]>(`/appointments/${appt.id}/blockers`).then(setRows).catch(() => {});
  }, [appt.id, appt.holding_up, appt.status]);
  if (!rows.length) return null;
  return (
    <p style={{ margin: 0, padding: "0.5rem 0.4rem 0" }}><strong>Holding them up:</strong>{" "}
      {rows.map((b, i) => <span key={b.key}>{i > 0 && ", "}{b.key === "doctor_busy" ? b.label : <Link href={b.fix_link}>{b.label}</Link>}</span>)}</p>
  );
}
