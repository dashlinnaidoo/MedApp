"use client";

import { useCallback, useEffect, useState } from "react";
import StaffNav from "../StaffNav";
import { api, label, type Role } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

type StaffRow = { id: string; email: string; full_name: string; role: Role; is_active: boolean; mfa_enabled: boolean };
type Block = { weekday: number; start_time: string; end_time: string; slot_minutes: number };
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const ROLES: Role[] = ["doctor", "nurse", "receptionist", "billing_admin", "practice_manager"];

export default function StaffAdmin() {
  const me = useStaff();
  const [rows, setRows] = useState<StaffRow[]>([]);
  const [form, setForm] = useState({ email: "", full_name: "", role: "receptionist", password: "" });
  const [editing, setEditing] = useState<StaffRow | null>(null);
  const [blocks, setBlocks] = useState<Block[]>([]);
  const [mfa, setMfa] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  const load = useCallback(() => api<StaffRow[]>("/staff").then(setRows).catch((e) => setError(e.message)), []);
  useEffect(() => { if (me) load(); }, [me, load]);

  async function add(e: React.FormEvent) {
    e.preventDefault(); setError("");
    try {
      await api("/staff", { method: "POST", body: JSON.stringify(form) });
      setForm({ email: "", full_name: "", role: "receptionist", password: "" });
      load();
    } catch (err) { setError((err as Error).message); }
  }

  async function openSchedule(s: StaffRow) {
    setEditing(s);
    const b = await api<Block[]>(`/staff/${s.id}/schedule`);
    setBlocks(b.map((x) => ({ ...x, start_time: x.start_time.slice(0, 5), end_time: x.end_time.slice(0, 5) })));
  }

  async function saveSchedule() {
    setError(""); setMsg("");
    try {
      await api(`/staff/${editing!.id}/schedule`, { method: "PUT", body: JSON.stringify(blocks) });
      setMsg("Working hours saved."); setEditing(null);
    } catch (err) { setError((err as Error).message); }
  }

  return (
    <>
      <StaffNav me={me} />
      <main>
        <h1>Staff</h1>
        {error && <p className="alert">{error}</p>}
        {msg && <p className="ok">{msg}</p>}
        <section className="card">
          <table>
            <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>MFA</th><th /></tr></thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.id} style={{ opacity: s.is_active ? 1 : 0.5 }}>
                  <td>{s.full_name}</td><td>{s.email}</td><td>{label(s.role)}</td>
                  <td>{s.mfa_enabled ? "On" : "Off"}</td>
                  <td className="row" style={{ gap: 4 }}>
                    {(s.role === "doctor" || s.role === "nurse") &&
                      <button className="small secondary" onClick={() => openSchedule(s)}>Working hours</button>}
                    {s.id !== me?.id && (
                      <button className="small secondary" onClick={async () => {
                        await api(`/staff/${s.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !s.is_active }) });
                        load();
                      }}>{s.is_active ? "Deactivate" : "Reactivate"}</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        {editing && (
          <section className="card">
            <h2>Working hours: {editing.full_name}</h2>
            {blocks.map((b, i) => (
              <div className="row" key={i}>
                <select value={b.weekday} onChange={(e) => setBlocks(blocks.map((x, j) => j === i ? { ...x, weekday: Number(e.target.value) } : x))}>
                  {DAYS.map((d, n) => <option key={d} value={n}>{d}</option>)}
                </select>
                <input type="time" value={b.start_time} onChange={(e) => setBlocks(blocks.map((x, j) => j === i ? { ...x, start_time: e.target.value } : x))} />
                <input type="time" value={b.end_time} onChange={(e) => setBlocks(blocks.map((x, j) => j === i ? { ...x, end_time: e.target.value } : x))} />
                <select value={b.slot_minutes} onChange={(e) => setBlocks(blocks.map((x, j) => j === i ? { ...x, slot_minutes: Number(e.target.value) } : x))}>
                  {[10, 15, 20, 30, 45, 60].map((m) => <option key={m} value={m}>{m}-minute slots</option>)}
                </select>
                <button className="small secondary" style={{ flex: "0 0 auto" }} onClick={() => setBlocks(blocks.filter((_, j) => j !== i))}>Remove</button>
              </div>
            ))}
            <p className="row">
              <button className="secondary" onClick={() => setBlocks([...blocks, { weekday: 0, start_time: "08:00", end_time: "17:00", slot_minutes: 15 }])}>Add hours</button>
              <button onClick={saveSchedule}>Save</button>
            </p>
          </section>
        )}

        <form className="card" onSubmit={add}>
          <h2>Add a staff member</h2>
          <div className="row">
            <div><label>Full name</label><input required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></div>
            <div><label>Email</label><input type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
            <div><label>Role</label>
              <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                {ROLES.map((r) => <option key={r} value={r}>{label(r)}</option>)}
              </select></div>
            <div><label>Temporary password (10+ characters)</label>
              <input type="password" minLength={10} required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></div>
          </div>
          <p><button type="submit">Add</button></p>
        </form>

        <section className="card">
          <h2>Your sign-in security</h2>
          {!mfa ? (
            <button onClick={async () => setMfa(await api("/auth/mfa/setup", { method: "POST" }))}>
              Turn on authenticator app (MFA)</button>
          ) : (
            <>
              <p>Add this key to Google Authenticator or Microsoft Authenticator (choose &quot;enter a setup key&quot;):</p>
              <p><code style={{ fontSize: "1.2rem" }}>{mfa.secret}</code></p>
              <p className="muted">From now on you&apos;ll need the 6-digit code from the app when you sign in.</p>
            </>
          )}
        </section>
      </main>
    </>
  );
}
