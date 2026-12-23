"use client";

import Pill from "../../Pill";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import Documents, { CardScan } from "../../Documents";
import BenefitChecks from "../../BenefitChecks";
import Choice from "../../Choice";
import FormAnswers from "../../FormAnswers";
import Results from "../../Results";
import StaffNav from "../../StaffNav";
import {
  CASHIER, CLINICAL, api, formatDate, formatTime, nice, rands, rxLine,
  type Appointment, type Consultation, type Invoice, type Patient,
} from "@/lib/api";
import {
  CHRONIC_CONDITIONS, COMMON_ALLERGIES, DEPENDANT_CODES, MEDICAL_AID_PLANS, MEDICAL_AID_SCHEMES, RELATIONSHIPS, SEXES,
} from "@/lib/options";
import { useStaff } from "@/lib/useStaff";

const EDITABLE: [keyof Patient | "proxy_relationship", string][] = [
  ["sex", "Sex"], ["mobile_number", "Mobile"], ["email", "Email"], ["address", "Address"], ["medical_aid_scheme", "Medical aid scheme"],
  ["medical_aid_plan", "Plan"], ["medical_aid_number", "Medical aid number"], ["dependant_code", "Dependant code"],
  ["main_member_name", "Main member (if not the patient)"], ["main_member_id_number", "Main member ID number"],
  ["proxy_name", "Next of kin / caregiver"], ["proxy_mobile", "Their mobile"], ["proxy_relationship", "Relationship"],
];

/** The right control for each editable field: dropdowns where the answers are known. */
function EditField({ k, value, onChange, scheme }: { k: string; value: string; onChange: (v: string) => void; scheme: string }) {
  if (k === "sex") return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Not recorded</option>{SEXES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
    </select>);
  if (k === "medical_aid_scheme")
    return <Choice ariaLabel="Medical aid scheme" value={value} onChange={onChange} options={MEDICAL_AID_SCHEMES} placeholder="None (private / cash)" />;
  if (k === "medical_aid_plan") return (<>
    <input list="plan-options" value={value} onChange={(e) => onChange(e.target.value)} />
    <datalist id="plan-options">{(MEDICAL_AID_PLANS[scheme] ?? []).map((p) => <option key={p} value={p} />)}</datalist></>);
  if (k === "dependant_code") return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Choose…</option>{DEPENDANT_CODES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
    </select>);
  if (k === "proxy_relationship")
    return <Choice ariaLabel="Relationship" value={value} onChange={onChange} options={RELATIONSHIPS} other={false} />;
  return <input value={value} onChange={(e) => onChange(e.target.value)} />;
}

export default function PatientProfile() {
  const { id } = useParams<{ id: string }>();
  const me = useStaff();
  const [p, setP] = useState<Patient | null>(null);
  const [family, setFamily] = useState<Patient[]>([]);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [consults, setConsults] = useState<Consultation[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [edit, setEdit] = useState<Record<string, string> | null>(null);
  // Bumped after a card scan so the documents list shows the new photo.
  const [docsVersion, setDocsVersion] = useState(0);
  const [allergy, setAllergy] = useState("");
  const [condition, setCondition] = useState("");
  const [error, setError] = useState("");

  const isClinician = !!me && CLINICAL.includes(me.role);
  const isCashier = !!me && CASHIER.includes(me.role);
  const canVerify = !!me && ["receptionist", "billing_admin", "practice_manager", "system_admin"].includes(me.role);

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

  async function verify(verified: boolean) {
    setError("");
    try {
      setP(await api<Patient>(`/patients/${id}/medical-aid/verify`, { method: "POST", body: JSON.stringify({ verified }) }));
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
            <Link href={`/messages?patient=${p.id}`}><button className="secondary">Message</button></Link>
            {isClinician && <a href="#results"><button className="secondary">Results</button></a>}
            <Link href={`/patients/new?guardian=${p.id}`}><button className="secondary">Add dependant</button></Link>
          </span>
        </div>
        {error && <p className="alert">{error}</p>}
        {p.allergies.length > 0 && <p className="alert"><strong>Allergies:</strong> {p.allergies.join(", ")}</p>}

        <section className="card">
          <h2>Details</h2>
          <p>Born {formatDate(p.date_of_birth)}. ID number {p.id_number ?? "not captured"}.
            Contact by <Pill s={p.contact_channel} /></p>
          {!p.popia_consent_at && (
            <div className="notice row" style={{ alignItems: "center", marginBottom: "0.6rem" }}>
              <span style={{ flex: "1 1 260px" }}><strong>No POPIA consent recorded.</strong> Ask the patient, or the parent of a child, for
                consent to keep and use their information.</span>
              <button className="small" style={{ flex: "0 0 auto" }} onClick={() => save({ popia_consent: true })}>Patient gave consent</button>
            </div>
          )}
          <div id="medical-aid" className={p.medical_aid_verified_at ? "ok" : p.medical_aid_number ? "notice" : "muted"}>
            {p.medical_aid_verified_at ? (
              <>Medical aid verified by {p.medical_aid_verified_by} on {formatDate(p.medical_aid_verified_at)}.{" "}
                {canVerify && <a href="#" onClick={(e) => { e.preventDefault(); verify(false); }}>Undo</a>}</>
            ) : p.medical_aid_number ? (
              <span className="row" style={{ alignItems: "center" }}>
                <span style={{ flex: "1 1 260px" }}><strong>Medical aid not verified yet.</strong> Compare the scheme, plan, member number and
                  dependant code with the card photo under Scanned documents below{canVerify ? ", then verify" : ""}.</span>
                {canVerify && <button className="small" style={{ flex: "0 0 auto" }} onClick={() => verify(true)}>Details match the card: verify</button>}
              </span>
            ) : "No medical aid on file. Scan the card with Edit details, or treat as a private patient."}
          </div>
          {canVerify && (p.medical_aid_number || p.guardian_patient_id) && <BenefitChecks patientId={p.id} />}
          {!edit ? (
            <>
              <table><tbody>
                {EDITABLE.map(([k, l]) => {
                  const v = (p as Record<string, unknown>)[k] as string | null;
                  return <tr key={k}><th>{l}</th><td>{(k === "sex" && v ? nice(v) : v) || "—"}</td></tr>;
                })}
                <tr><th>Chronic conditions</th><td>{p.chronic_conditions.join(", ") || "—"}</td></tr>
              </tbody></table>
              <p><button className="secondary" onClick={() =>
                setEdit(Object.fromEntries(EDITABLE.map(([k]) => [k, ((p as Record<string, unknown>)[k] as string) ?? ""])))}>Edit details</button></p>
            </>
          ) : (
            <form onSubmit={(e) => { e.preventDefault();
              save(Object.fromEntries(Object.entries(edit).map(([k, v]) => [k, v || null]))); }}>
              <CardScan path={`/patients/${p.id}/medical-aid-card`} onRead={(d) => {
                setDocsVersion((n) => n + 1);
                setEdit((f) => f && ({
                  ...f,
                  medical_aid_scheme: d.medical_aid_scheme ?? f.medical_aid_scheme,
                  medical_aid_plan: d.medical_aid_plan ?? f.medical_aid_plan,
                  medical_aid_number: d.medical_aid_number ?? f.medical_aid_number,
                  dependant_code: d.dependant_code ?? f.dependant_code,
                }));
              }} />
              <div className="row">
                {EDITABLE.map(([k, l]) => (
                  <div key={k}><label>{l}</label>
                    <EditField k={k} value={edit[k]} scheme={edit.medical_aid_scheme}
                      onChange={(v) => setEdit({ ...edit, [k]: v })} /></div>
                ))}
              </div>
              <p className="row"><button type="submit">Save</button>
                <button type="button" className="secondary" onClick={() => setEdit(null)}>Cancel</button></p>
            </form>
          )}
          <div className="row" style={{ alignItems: "flex-start" }}>
            <div><Choice ariaLabel="Add an allergy" placeholder="Add an allergy…" value={allergy} onChange={setAllergy}
              options={COMMON_ALLERGIES.filter((a) => !p.allergies.includes(a))} /></div>
            <button style={{ flex: "0 0 auto" }} disabled={!allergy}
              onClick={() => { save({ allergies: [...p.allergies, allergy] }); setAllergy(""); }}>Add allergy</button>
            <div><Choice ariaLabel="Add a chronic condition" placeholder="Add a chronic condition…" value={condition}
              onChange={setCondition} options={CHRONIC_CONDITIONS.filter((c) => !p.chronic_conditions.includes(c))} /></div>
            <button style={{ flex: "0 0 auto" }} disabled={!condition}
              onClick={() => { save({ chronic_conditions: [...p.chronic_conditions, condition] }); setCondition(""); }}>Add condition</button>
          </div>
        </section>

        {isClinician && me && <Results patient={p} role={me.role} />}
        {isClinician && <FormAnswers patientId={p.id} />}

        <Documents key={docsVersion} staff paths={{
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
                {c.prescriptions.length > 0 && <p>Rx: {c.prescriptions.map(rxLine).join("; ")}</p>}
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
