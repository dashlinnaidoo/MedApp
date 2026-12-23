"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import StaffNav from "../StaffNav";
import BookingSetup from "./BookingSetup";
import AutomaticMessages from "./AutomaticMessages";
import PatientAnswers from "./PatientAnswers";
import { DaysOff } from "../WorkCalendar";
import { api, label, type DayOff, type Practice, type Role } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

type StaffRow = { id: string; email: string; full_name: string; role: Role; is_active: boolean; mfa_enabled: boolean;
  hpcsa_number: string | null; qualification: string | null };
const isClinician = (r: string) => r === "doctor" || r === "nurse";
const EMPTY_FORM = { email: "", full_name: "", role: "receptionist", password: "", hpcsa_number: "", qualification: "" };
const ROLES: Role[] = ["doctor", "nurse", "receptionist", "billing_admin", "practice_manager"];

export default function StaffAdmin() {
  const me = useStaff();
  const [rows, setRows] = useState<StaffRow[]>([]);
  const [form, setForm] = useState(EMPTY_FORM);
  const [reg, setReg] = useState<StaffRow | null>(null);
  const [practice, setPractice] = useState<Practice | null>(null);
  const [closed, setClosed] = useState<DayOff[]>([]);
  const [mfa, setMfa] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  const load = useCallback(() => api<StaffRow[]>("/staff").then(setRows).catch((e) => setError(e.message)), []);
  const loadClosed = useCallback(() => api<DayOff[]>("/days-off").then(setClosed).catch((e) => setError(e.message)), []);
  useEffect(() => {
    if (!me) return;
    load(); loadClosed();
    api<Practice>("/practice").then(setPractice).catch((e) => setError(e.message));
  }, [me, load, loadClosed]);

  async function savePractice(e: React.FormEvent) {
    e.preventDefault(); setError(""); setMsg("");
    try {
      setPractice(await api<Practice>("/practice", { method: "PUT", body: JSON.stringify(practice) }));
      setMsg("Practice details saved. They now print on prescriptions, sick notes and invoices.");
    } catch (err) { setError((err as Error).message); }
  }

  async function saveRegistration(e: React.FormEvent) {
    e.preventDefault(); setError(""); setMsg("");
    try {
      await api(`/staff/${reg!.id}`, { method: "PATCH", body: JSON.stringify({
        hpcsa_number: reg!.hpcsa_number?.trim() || null, qualification: reg!.qualification?.trim() || null }) });
      setMsg(`Registration details saved for ${reg!.full_name}.`); setReg(null); load();
    } catch (err) { setError((err as Error).message); }
  }

  const field = (k: keyof Omit<Practice, "id">, text: string, hint?: string) => (
    <div><label htmlFor={`p-${k}`}>{text}{hint && <span className="muted" style={{ fontWeight: 400 }}> ({hint})</span>}</label>
      <input id={`p-${k}`} value={practice?.[k] ?? ""} required={k === "name"}
        onChange={(e) => setPractice({ ...practice!, [k]: e.target.value })} /></div>
  );

  async function add(e: React.FormEvent) {
    e.preventDefault(); setError("");
    try {
      const clin = isClinician(form.role);
      await api("/staff", { method: "POST", body: JSON.stringify({ ...form,
        hpcsa_number: clin && form.hpcsa_number.trim() ? form.hpcsa_number.trim() : null,
        qualification: clin && form.qualification.trim() ? form.qualification.trim() : null }) });
      setForm(EMPTY_FORM);
      load();
    } catch (err) { setError((err as Error).message); }
  }

  async function runClosed(done: string, work: () => Promise<unknown>) {
    setError(""); setMsg("");
    try { await work(); setMsg(done); await loadClosed(); return true; }
    catch (err) { setError((err as Error).message); return false; }
    finally { window.scrollTo({ top: 0, behavior: "smooth" }); }  // the message is at the top
  }

  return (
    <>
      <StaffNav me={me} />
      <main>
        <h1>Practice and staff</h1>
        {error && <p className="alert" role="alert">{error}</p>}
        {msg && <p className="ok" role="status">{msg}</p>}

        {practice && (
          <form className="card" onSubmit={savePractice}>
            <h2>Practice details</h2>
            <p className="muted">Printed on every prescription, medical certificate and invoice. Medical aids need the
              practice number on every claim.</p>
            <div className="row">
              {field("name", "Practice name")}
              {field("bhf_practice_number", "Practice number", "BHF / PCNS")}
            </div>
            <div className="row">{field("address", "Physical address")}</div>
            <div className="row">
              {field("phone", "Phone")}
              {field("email", "Email")}
              {field("vat_number", "VAT number", "only if VAT registered")}
            </div>
            <p><button type="submit">Save practice details</button></p>
          </form>
        )}

        {me && <PatientAnswers />}
        {me && <AutomaticMessages />}

        <section className="card">
          <h2>Staff</h2>
          <div className="table-wrap">
          <table>
            <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Registration</th><th>MFA</th><th /></tr></thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.id} style={{ opacity: s.is_active ? 1 : 0.5 }}>
                  <td>{s.full_name}</td><td>{s.email}</td><td>{label(s.role)}</td>
                  <td>{isClinician(s.role)
                    ? (s.hpcsa_number ? <>{s.hpcsa_number}{s.qualification && <><br /><small className="muted">{s.qualification}</small></>}</>
                      : <span className="pill s-pending">Missing</span>)
                    : <span className="muted">Not needed</span>}</td>
                  <td>{s.mfa_enabled ? "On" : "Off"}</td>
                  <td className="row" style={{ gap: 4 }}>
                    {isClinician(s.role) && <>
                      {s.role === "doctor" && <Link href={`/calendar?staff=${s.id}`}><button className="small secondary">Calendar</button></Link>}
                      <button className="small secondary" onClick={() => setReg(s)}>Registration</button>
                    </>}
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
          </div>
        </section>

        {reg && (
          <form className="card" onSubmit={saveRegistration}>
            <h2>Registration: {reg.full_name}</h2>
            <p className="muted">By law, prescriptions and medical certificates must show the prescriber&apos;s qualification
              and council registration number (HPCSA for doctors, SANC for nurses).</p>
            <div className="row">
              <div><label htmlFor="r-num">{reg.role === "nurse" ? "SANC" : "HPCSA"} registration number</label>
                <input id="r-num" placeholder={reg.role === "nurse" ? "e.g. 12345678" : "e.g. MP0123456"}
                  value={reg.hpcsa_number ?? ""} onChange={(e) => setReg({ ...reg, hpcsa_number: e.target.value })} /></div>
              <div><label htmlFor="r-q">Qualification</label>
                <input id="r-q" placeholder="e.g. MBChB (Wits)" value={reg.qualification ?? ""}
                  onChange={(e) => setReg({ ...reg, qualification: e.target.value })} /></div>
            </div>
            <p className="row">
              <button type="button" className="secondary" onClick={() => setReg(null)}>Cancel</button>
              <button type="submit">Save</button>
            </p>
          </form>
        )}

        <DaysOff title="Days the practice is closed" rows={closed} run={runClosed}
          help="For days when no doctor can be booked, such as an election day or a year-end closure. Public holidays are closed already." />

        {me && <BookingSetup />}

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
          {isClinician(form.role) && (
            <div className="row">
              <div><label>{form.role === "nurse" ? "SANC" : "HPCSA"} registration number</label>
                <input value={form.hpcsa_number} onChange={(e) => setForm({ ...form, hpcsa_number: e.target.value })} /></div>
              <div><label>Qualification</label>
                <input placeholder="e.g. MBChB" value={form.qualification} onChange={(e) => setForm({ ...form, qualification: e.target.value })} /></div>
            </div>
          )}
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
