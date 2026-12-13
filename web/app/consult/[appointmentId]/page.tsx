"use client";

import Pill from "../../Pill";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import StaffNav from "../../StaffNav";
import { api, formatDate, type Consultation, type Patient } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

type Code = { code: string; description: string };
type Tariff = { code: string; description: string; amount_cents: number };

const VITALS: [string, string][] = [
  ["bp_systolic", "BP systolic"], ["bp_diastolic", "BP diastolic"], ["pulse", "Pulse"],
  ["temperature_c", "Temp °C"], ["resp_rate", "Resp. rate"], ["spo2", "SpO₂ %"],
  ["weight_kg", "Weight kg"], ["height_cm", "Height cm"], ["glucose_mmol", "Glucose mmol/L"],
];

export default function ConsultationScreen() {
  const { appointmentId } = useParams<{ appointmentId: string }>();
  const me = useStaff();
  const [c, setC] = useState<Consultation | null>(null);
  const [draft, setDraft] = useState<Consultation | null>(null);
  const [patient, setPatient] = useState<Patient | null>(null);
  const [tariffs, setTariffs] = useState<Tariff[]>([]);
  const [icdQ, setIcdQ] = useState("");
  const [icdHits, setIcdHits] = useState<Code[]>([]);
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const isDoctor = me?.role === "doctor";

  useEffect(() => {
    if (!me) return;
    api<Consultation>("/consultations", { method: "POST", body: JSON.stringify({ appointment_id: appointmentId }) })
      .then((x) => { setC(x); setDraft(x); return api<Patient>(`/patients/${x.patient_id}`); })
      .then(setPatient)
      .catch((e) => setError(e.message));
    if (me.role === "doctor") api<Tariff[]>("/tariffs").then(setTariffs).catch(() => {});
  }, [appointmentId, me]);

  useEffect(() => {
    if (icdQ.trim().length < 2) { setIcdHits([]); return; }
    const t = setTimeout(() => api<Code[]>(`/icd10?q=${encodeURIComponent(icdQ)}`).then(setIcdHits), 200);
    return () => clearTimeout(t);
  }, [icdQ]);

  if (!c || !draft) return (<><StaffNav me={me} /><main>{error ? <p className="alert">{error}</p> : "Loading…"}</main></>);

  const set = <K extends keyof Consultation>(k: K, v: Consultation[K]) => setDraft({ ...draft, [k]: v });
  const signed = c.status === "signed";

  async function save() {
    setError(""); setMsg("");
    const fields = isDoctor
      ? ["vitals", "symptoms", "examination", "diagnoses", "procedures", "treatment_plan", "prescriptions",
         "follow_up", "sick_note_days"] as const
      : ["vitals", "symptoms"] as const;
    const body: Record<string, unknown> = {};
    for (const f of fields) {
      if (JSON.stringify(draft![f]) !== JSON.stringify(c![f])) body[f] = draft![f];
    }
    if (Object.keys(body).length === 0) { setMsg("No changes"); return; }
    if (body.vitals) {
      body.vitals = Object.fromEntries(Object.entries(draft!.vitals).filter(([, v]) => v !== null && v !== undefined && !Number.isNaN(v)));
    }
    if (signed) body.amendment_reason = reason;
    try {
      const x = await api<Consultation>(`/consultations/${c!.id}`, { method: "PATCH", body: JSON.stringify(body) });
      setC(x); setDraft(x); setReason(""); setMsg(`Saved (version ${x.version})`);
    } catch (e) { setError((e as Error).message); }
  }

  async function sign() {
    await save();
    try {
      const x = await api<Consultation>(`/consultations/${c!.id}/sign`, { method: "POST" });
      setC(x); setDraft(x); setMsg("Signed. A draft invoice has been sent to billing.");
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <>
      <StaffNav me={me} />
      <main>
        <div className="row">
          <h1>{patient ? `${patient.first_name} ${patient.last_name}` : "Consultation"}</h1>
          <span className="row" style={{ flex: "0 0 auto" }}>
            <Pill s={c.status} /> <span className="muted">version {c.version}</span>
            {patient && <Link href={`/patients/${patient.id}`}>History</Link>}
            <Link href={`/print/${c.id}`}>Print documents</Link>
          </span>
        </div>
        {patient && (
          <p className="muted">Born {formatDate(patient.date_of_birth)}. Medical aid: {patient.medical_aid_scheme ?? "none, private patient"}.
            {patient.chronic_conditions.length > 0 && ` Chronic conditions: ${patient.chronic_conditions.join(", ")}.`}</p>
        )}
        {patient && patient.allergies.length > 0 && (
          <p className="alert"><strong>Allergies:</strong> {patient.allergies.join(", ")}</p>
        )}
        {error && <p className="alert">{error}</p>}
        {msg && <p className="ok">{msg}</p>}

        <section className="card">
          <h2>Vitals</h2>
          <div className="row">
            {VITALS.map(([k, l]) => (
              <div key={k}><label>{l}</label>
                <input type="number" step="any" value={draft.vitals[k] ?? ""}
                  onChange={(e) => set("vitals", { ...draft.vitals, [k]: e.target.value === "" ? null : Number(e.target.value) })} />
              </div>
            ))}
          </div>
          <label>Symptoms / reason for visit</label>
          <textarea value={draft.symptoms} onChange={(e) => set("symptoms", e.target.value)} />
        </section>

        {isDoctor && (
          <>
            <section className="card">
              <h2>Examination and diagnosis</h2>
              <label>Examination findings</label>
              <textarea value={draft.examination} onChange={(e) => set("examination", e.target.value)} />
              <label>Diagnosis (ICD-10)</label>
              {draft.diagnoses.map((d, i) => (
                <p key={d.code}><code>{d.code}</code> {d.description}{" "}
                  <button className="small secondary" onClick={() => set("diagnoses", draft.diagnoses.filter((_, j) => j !== i))}>Remove</button></p>
              ))}
              <input placeholder="Search ICD-10 by code or words, e.g. 'hypertension' or 'J06'" value={icdQ}
                onChange={(e) => setIcdQ(e.target.value)} />
              {icdHits.map((h) => (
                <p key={h.code}><button className="small secondary" onClick={() => {
                  if (!draft.diagnoses.some((d) => d.code === h.code)) set("diagnoses", [...draft.diagnoses, h]);
                  setIcdQ("");
                }}>Add</button> <code>{h.code}</code> {h.description}</p>
              ))}
            </section>

            <section className="card">
              <h2>Treatment</h2>
              <label>Treatment plan</label>
              <textarea value={draft.treatment_plan} onChange={(e) => set("treatment_plan", e.target.value)} />
              <label>Prescriptions</label>
              {draft.prescriptions.map((r, i) => (
                <div className="row" key={i}>
                  <input placeholder="Medicine and strength" value={r.medicine}
                    onChange={(e) => set("prescriptions", draft.prescriptions.map((x, j) => j === i ? { ...x, medicine: e.target.value } : x))} />
                  <input placeholder="Dose, e.g. 1 tablet twice a day" value={r.dose}
                    onChange={(e) => set("prescriptions", draft.prescriptions.map((x, j) => j === i ? { ...x, dose: e.target.value } : x))} />
                  <input placeholder="Duration / instructions" value={r.instructions}
                    onChange={(e) => set("prescriptions", draft.prescriptions.map((x, j) => j === i ? { ...x, instructions: e.target.value } : x))} />
                  <button className="small secondary" style={{ flex: "0 0 auto" }}
                    onClick={() => set("prescriptions", draft.prescriptions.filter((_, j) => j !== i))}>Remove</button>
                </div>
              ))}
              <p><button className="secondary" onClick={() => set("prescriptions",
                [...draft.prescriptions, { medicine: "", dose: "", instructions: "" }])}>Add medicine</button></p>
              <div className="row">
                <div><label>Sick note (days off work)</label>
                  <input type="number" min={0} max={60} value={draft.sick_note_days ?? ""}
                    onChange={(e) => set("sick_note_days", e.target.value === "" ? null : Number(e.target.value))} /></div>
                <div><label>Follow-up</label>
                  <input value={draft.follow_up} onChange={(e) => set("follow_up", e.target.value)} /></div>
              </div>
            </section>

            <section className="card">
              <h2>Billing items</h2>
              <p className="muted">These become the draft invoice when you sign. Billing reviews it before it is final.</p>
              {draft.procedures.map((p, i) => (
                <p key={i}><code>{p.code}</code> {p.description} × {p.quantity}{" "}
                  <button className="small secondary" onClick={() => set("procedures", draft.procedures.filter((_, j) => j !== i))}>Remove</button></p>
              ))}
              <select value="" onChange={(e) => {
                const t = tariffs.find((x) => x.code === e.target.value);
                if (t) set("procedures", [...draft.procedures, { code: t.code, description: t.description, quantity: 1 }]);
              }}>
                <option value="">Add an item…</option>
                {tariffs.map((t) => <option key={t.code} value={t.code}>{t.code} {t.description}</option>)}
              </select>
            </section>
          </>
        )}

        <section className="card">
          {signed && isDoctor && (
            <><label>Reason for amending this signed record (required)</label>
              <input value={reason} onChange={(e) => setReason(e.target.value)} /></>
          )}
          <p className="row">
            {(!signed || isDoctor) && <button onClick={save} disabled={signed && !reason}>
              {signed ? "Save amendment" : "Save"}</button>}
            {isDoctor && !signed && <button onClick={sign}>Sign and finish</button>}
          </p>
          {!isDoctor && <p className="muted">Nurses record vitals and symptoms. The doctor completes the rest.</p>}
        </section>
      </main>
    </>
  );
}
