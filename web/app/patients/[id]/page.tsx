"use client";

import Pill from "../../Pill";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import Documents from "../../Documents";
import StaffNav from "../../StaffNav";
import {
  CASHIER, CLINICAL, api, formatDate, formatTime, label, rands,
  type Appointment, type Consultation, type Invoice, type Patient,
} from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

const EDITABLE: [keyof Patient, string][] = [
  ["mobile_number", "Mobile"], ["email", "Email"], ["medical_aid_scheme", "Medical aid scheme"],
  ["medical_aid_plan", "Plan"], ["medical_aid_number", "Medical aid number"], ["dependant_code", "Dependant code"],
  ["proxy_name", "Next of kin / caregiver"], ["proxy_mobile", "Their mobile"],
];

export default function PatientProfile() {
  const { id } = useParams<{ id: string }>();
  const me = useStaff();
  const [p, setP] = useState<Patient | null>(null);
  const [family, setFamily] = useState<Patient[]>([]);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [consults, setConsults] = useState<Consultation[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [edit, setEdit] = useState<Record<string, string> | null>(null);
  const [allergy, setAllergy] = useState("");
  const [error, setError] = useState("");

  const isClinician = !!me && CLINICAL.includes(me.role);
  const isCashier = !!me && CASHIER.includes(me.role);

  useEffect(() => {
    if (!me) return;
    api<Patient>(`/patients/${id}`).then(setP).catch((e) => setError(e.message));
    api<Patient[]>(`/patients/${id}/dependants`).then(setFamily).catch(() => {});
    api<Appointment[]>(`/appointments/by-patient/${id}`).then(setAppts).catch(() => {});
    if (isClinician) api<Consultation[]>(`/patients/${id}/consultations`).then(setConsults).catch(() => {});
    if (isCashier) api<Invoice[]>(`/invoices?patient_id=${id}`).then(setInvoices).catch(() => {});
  }, [id, me, isClinician, isCashier]);

  async function save(changes: Record<string, unknown>) {
    setError("");
    try {
      setP(await api<Patient>(`/patients/${id}`, { method: "PATCH", body: JSON.stringify(changes) }));
      setEdit(null);
    } catch (e) { setError((e as Error).message); }
  }

  if (!p) return (<><StaffNav me={me} /><main>{error ? <p className="alert">{error}</p> : "Loading…"}</main></>);

  return (
    <>
      <StaffNav me={me} />
      <main>
        <div className="row">
          <h1>{p.first_name} {p.last_name}</h1>
          <span className="row" style={{ flex: "0 0 auto" }}>
            <Link href={`/book?patient=${p.id}`}><button>Book</button></Link>
            <Link href={`/patients/new?guardian=${p.id}`}><button className="secondary">Add dependant</button></Link>
          </span>
        </div>
        {error && <p className="alert">{error}</p>}
        {p.allergies.length > 0 && <p className="alert"><strong>Allergies:</strong> {p.allergies.join(", ")}</p>}

        <section className="card">
          <h2>Details</h2>
          <p>Born {formatDate(p.date_of_birth)}. ID number {p.id_number ?? "not captured"}.
            Contact by <Pill s={p.contact_channel} /></p>
          {!edit ? (
            <>
              <table><tbody>
                {EDITABLE.map(([k, l]) => <tr key={k}><th>{l}</th><td>{(p[k] as string) || "—"}</td></tr>)}
                <tr><th>Chronic conditions</th><td>{p.chronic_conditions.join(", ") || "—"}</td></tr>
              </tbody></table>
              <p><button className="secondary" onClick={() =>
                setEdit(Object.fromEntries(EDITABLE.map(([k]) => [k, (p[k] as string) ?? ""])))}>Edit details</button></p>
            </>
          ) : (
            <form onSubmit={(e) => { e.preventDefault();
              save(Object.fromEntries(Object.entries(edit).map(([k, v]) => [k, v || null]))); }}>
              <div className="row">
                {EDITABLE.map(([k, l]) => (
                  <div key={k}><label>{l}</label>
                    <input value={edit[k]} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} /></div>
                ))}
              </div>
              <p className="row"><button type="submit">Save</button>
                <button type="button" className="secondary" onClick={() => setEdit(null)}>Cancel</button></p>
            </form>
          )}
          <div className="row">
            <input placeholder="Add an allergy" value={allergy} onChange={(e) => setAllergy(e.target.value)} />
            <button style={{ flex: "0 0 auto" }} disabled={!allergy}
              onClick={() => { save({ allergies: [...p.allergies, allergy] }); setAllergy(""); }}>Add allergy</button>
          </div>
        </section>

        <Documents staff paths={{
          list: `/patients/${p.id}/documents`, upload: `/patients/${p.id}/documents`,
          file: (d) => `/documents/${d}/file`, remove: (d) => `/documents/${d}/remove`,
        }} />

        {family.length > 0 && (
          <section className="card"><h2>Dependants</h2>
            {family.map((f) => <p key={f.id}><Link href={`/patients/${f.id}`}>{f.first_name} {f.last_name}</Link></p>)}
          </section>
        )}

        <section className="card">
          <h2>Appointments</h2>
          {appts.length === 0 && <p className="muted">None yet.</p>}
          <table><tbody>
            {appts.map((a) => (
              <tr key={a.id}><td>{formatDate(a.starts_at)} {formatTime(a.starts_at)}</td><td>{a.consultation_type}</td>
                <td><Pill s={a.status} /></td><td><code>{a.reference}</code></td></tr>
            ))}
          </tbody></table>
        </section>

        {isClinician && (
          <section className="card">
            <h2>Medical timeline</h2>
            {consults.length === 0 && <p className="muted">No consultations yet.</p>}
            {consults.map((c) => (
              <div key={c.id} style={{ borderBottom: "1px solid var(--border)", padding: "0.5rem 0" }}>
                <strong>{formatDate(c.created_at)}</strong> <Pill s={c.status} />{" "}
                {c.diagnoses.map((d) => `${d.code} ${d.description}`).join("; ")}
                {c.symptoms && <p className="muted">{c.symptoms}</p>}
                {c.prescriptions.length > 0 && <p>Rx: {c.prescriptions.map((r) => `${r.medicine} ${r.dose}`).join("; ")}</p>}
                <p className="row">
                  {c.appointment_id && <Link href={`/consult/${c.appointment_id}`}>Open</Link>}
                  <Link href={`/print/${c.id}`}>Print documents</Link>
                </p>
              </div>
            ))}
          </section>
        )}

        {isCashier && (
          <section className="card">
            <h2>Account</h2>
            {invoices.length === 0 && <p className="muted">No invoices.</p>}
            <table><tbody>
              {invoices.map((i) => (
                <tr key={i.id}><td>{i.number}</td><td>{formatDate(i.created_at)}</td><td>{rands(i.total_cents)}</td>
                  <td>Balance {rands(i.balance_cents)}</td><td><Pill s={i.status} /></td></tr>
              ))}
            </tbody></table>
            <Link href="/billing">Go to billing</Link>
          </section>
        )}
      </main>
    </>
  );
}
