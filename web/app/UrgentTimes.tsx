"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { UrgentSlot } from "@/lib/beforeVisit";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

/** Times each week that only the practice can book, for patients who must be seen today. */
export default function UrgentTimes({ staffId }: { staffId: string }) {
  const [slots, setSlots] = useState<UrgentSlot[] | null>(null);
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  const show = (rows: UrgentSlot[]) => setSlots(rows.map((r) => ({ ...r, start_time: r.start_time.slice(0, 5) })));
  useEffect(() => { api<UrgentSlot[]>(`/staff/${staffId}/urgent-slots`).then(show).catch((e) => setMessage({ text: e.message, ok: false })); }, [staffId]);
  if (!slots) return message ? <p className="alert" role="alert">{message.text}</p> : null;
  const change = (i: number, part: Partial<UrgentSlot>) => setSlots(slots.map((x, j) => (j === i ? { ...x, ...part } : x)));

  async function save(e: React.FormEvent) {
    e.preventDefault(); setMessage(null);
    try {
      show(await api<UrgentSlot[]>(`/staff/${staffId}/urgent-slots`, { method: "PUT", body: JSON.stringify(slots) }));
      setMessage({ text: "Urgent times saved.", ok: true });
    } catch (err) { setMessage({ text: (err as Error).message, ok: false }); }
  }
  return (
    <form className="card" onSubmit={save}>
      <h2>Times kept for urgent visits</h2>
      <p className="muted">Patients can&apos;t book these themselves. Reception sees them marked Urgent. They must fall inside the working days above.</p>
      {slots.length === 0 && <p className="muted">None kept.</p>}
      {slots.map((x, i) => (
        <div key={i} className="buttons" style={{ marginBottom: "0.5rem" }}>
          <select aria-label="Day" value={x.weekday} style={{ width: 150 }} onChange={(e) => change(i, { weekday: Number(e.target.value) })}>
            {DAYS.map((d, n) => <option key={d} value={n}>{d}</option>)}</select>
          <input type="time" aria-label="Starts at" required value={x.start_time} style={{ width: 130 }} onChange={(e) => change(i, { start_time: e.target.value })} />
          <select aria-label="Length" value={x.minutes} style={{ width: 150 }} onChange={(e) => change(i, { minutes: Number(e.target.value) })}>
            {[...new Set([10, 15, 20, 30, 45, 60, x.minutes])].sort((a, b) => a - b).map((m) => <option key={m} value={m}>{m} minutes</option>)}</select>
          <button type="button" className="small secondary" onClick={() => setSlots(slots.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      {message && <p className={message.ok ? "ok" : "error"} role={message.ok ? "status" : "alert"}>{message.text}</p>}
      <p className="buttons" style={{ marginBottom: 0 }}>
        <button type="button" className="secondary" onClick={() => setSlots([...slots, { weekday: slots.at(-1)?.weekday ?? 0, start_time: "", minutes: 15 }])}>Add a time</button>
        <button type="submit">Save urgent times</button>
      </p>
    </form>
  );
}
