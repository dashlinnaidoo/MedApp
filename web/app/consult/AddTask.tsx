"use client";

import { useState } from "react";
import { api } from "@/lib/api";

const FOR = [
  { value: "receptionist", label: "Reception", kind: "general" }, { value: "billing_admin", label: "Billing", kind: "general" },
  { value: "nurse", label: "A nurse (clinical)", kind: "clinical" }, { value: "doctor", label: "A doctor (clinical)", kind: "clinical" },
];
const newForm = () => ({ title: "", who: "receptionist", due: "", request_id: `${Date.now()}-${Math.random()}` });

/** A task for a colleague about this visit. Only doctors and nurses can read the clinical ones. */
export default function AddTask({ appointmentId }: { appointmentId: string }) {
  const [form, setForm] = useState(newForm);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const who = FOR.find((f) => f.value === form.who)!;

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(""); setMsg("");
    try {
      await api("/tasks", { method: "POST", body: JSON.stringify({ title: form.title, kind: who.kind, assigned_role: who.value,
        appointment_id: appointmentId, due_at: form.due ? `${form.due}T17:00:00+02:00` : null, request_id: form.request_id }) });
      setMsg(`Task added for ${who.label.replace(" (clinical)", "").toLowerCase()}.`);
      setForm(newForm());
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <form onSubmit={add}>
      <h3>Add a task</h3>
      <div className="row" style={{ alignItems: "flex-end" }}>
        <div style={{ flex: "2 1 260px" }}><label htmlFor="task-title">What needs to be done?</label>
          <input id="task-title" required maxLength={200} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></div>
        <div><label htmlFor="task-who">For</label>
          <select id="task-who" value={form.who} onChange={(e) => setForm({ ...form, who: e.target.value })}>
            {FOR.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}</select></div>
        <div><label htmlFor="task-due">By (optional)</label>
          <input id="task-due" type="date" value={form.due} onChange={(e) => setForm({ ...form, due: e.target.value })} /></div>
        <button type="submit" className="secondary" style={{ flex: "0 0 auto" }} disabled={busy}>Add task</button>
      </div>
      {who.kind === "general" && <p className="muted">Leave out anything medical: this task is read at the front desk.</p>}
      {error && <p className="alert" role="alert">{error}</p>}
      {msg && <p className="ok" role="status">{msg}</p>}
    </form>
  );
}
