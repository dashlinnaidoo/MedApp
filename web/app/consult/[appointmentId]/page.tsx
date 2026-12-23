"use client";

import Pill from "../../Pill";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import StaffNav from "../../StaffNav";
import Choice from "../../Choice";
import Documents from "../../Documents";
import VisitTasks from "../../VisitTasks";
import AddTask from "../AddTask";
import ClinicalPanel from "../ClinicalPanel";
import Referrals from "../Referrals";
import SaveStatus from "../SaveStatus";
import { useLeaveWarning } from "../useLeaveWarning";
import { BILL_TO, TIME_ZONE, api, formatDate, type BillTo, type Consultation, type Patient, type Prescription, type Result } from "@/lib/api";
import { allergyClash } from "@/lib/allergies";
import { badVitals } from "@/lib/notes";
import ExpectedTests from "../../ExpectedTests";
import {
  FOLLOW_UPS, RX_DOSES, RX_DURATIONS, RX_FREQUENCIES, RX_INSTRUCTIONS, RX_ROUTES, SICK_NOTE_DAYS,
} from "@/lib/options";
import { useLive } from "@/lib/useLive";
import { useNotes, type SaveResult } from "@/lib/useNotes";
import { useStaff } from "@/lib/useStaff";
import type { StaffAppointment } from "@/lib/visitFlow";

type Code = { code: string; description: string };
type Tariff = { code: string; description: string; amount_cents: number };

// Label, and the lowest and highest value the record accepts (same limits as the server).
const VITALS: [string, string, number, number][] = [
  ["bp_systolic", "BP systolic", 40, 300], ["bp_diastolic", "BP diastolic", 20, 200], ["pulse", "Pulse", 20, 250],
  ["temperature_c", "Temp °C", 30, 45], ["resp_rate", "Resp. rate", 4, 80], ["spo2", "SpO₂ %", 50, 100],
  ["weight_kg", "Weight kg", 0.3, 400], ["height_cm", "Height cm", 20, 250], ["glucose_mmol", "Glucose mmol/L", 0.5, 50],
];

const LIMITS = Object.fromEntries(VITALS.map(([k, , lo, hi]) => [k, [lo, hi] as const]));
// What each role writes. The rest of the record is only read.
const DOCTOR_BOXES = ["vitals", "symptoms", "examination", "diagnoses", "procedures", "treatment_plan", "prescriptions",
  "follow_up", "sick_note_days", "sick_note_from", "sick_note_fitness", "sick_note_show_diagnosis",
  "notes", "patient_summary", "bill_to", "billing_note", "procedures_note"];
const NURSE_BOXES = ["vitals", "symptoms"];

/** Which vitals are outside what the record accepts, with a message for each. */
function vitalsProblems(v: Record<string, number | null>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, label, lo, hi] of VITALS) {
    const x = v[k];
    if (x == null || Number.isNaN(x)) continue;
    if (x < lo || x > hi) out[k] = `${label.replace(/ (°C|%|kg|cm|mmol\/L)$/, "")} must be between ${lo} and ${hi}.`;
  }
  const high = v.bp_systolic, low = v.bp_diastolic;
  if (!Object.keys(out).length && high != null && low != null && low >= high)
    out.bp_diastolic = "The second blood pressure number must be lower than the first.";
  return out;
}

const rxText = (r: Prescription) =>
  [r.medicine, [r.dose, r.frequency?.toLowerCase()].filter(Boolean).join(" "), r.duration ? `for ${r.duration}` : ""]
    .filter(Boolean).join(", ");

const iso = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: TIME_ZONE }); // YYYY-MM-DD here, not in UTC
const daysAgo = (n: number) => iso(new Date(Date.now() - n * 86400000));

export default function ConsultationScreen() {
  const { appointmentId } = useParams<{ appointmentId: string }>();
  const me = useStaff();
  const isDoctor = me?.role === "doctor";
  const notes = useNotes<Consultation>({ call: api, fields: isDoctor ? DOCTOR_BOXES : NURSE_BOXES, limits: LIMITS });
  const { saved: c, draft, set, show, refresh } = notes;
  const [prep, setPrep] = useState("");
  const [patient, setPatient] = useState<Patient | null>(null);
  const [tariffs, setTariffs] = useState<Tariff[]>([]);
  const [icdQ, setIcdQ] = useState("");
  const [icdHits, setIcdHits] = useState<Code[]>([]);
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  // Buttons wait for the last press to finish, so a double click can't sign twice.
  const [busy, setBusy] = useState(false);
  const run = (fn: () => Promise<unknown>) => async () => {
    if (busy) return;
    setBusy(true);
    try { await fn(); } finally { setBusy(false); }
  };

  useLeaveWarning(notes.unsaved, async () => c?.status === "draft" && !notes.left.length
    && !badVitals(draft!.vitals, LIMITS).length && (await notes.save()) !== "stopped");
  // The nurse finished the vitals, or the visit was signed on another screen.
  useLive((e) => { if (["queue.changed", "vitals.done", "visit.signed"].includes(e.type)) refresh(); }, !!c);
  useEffect(() => {
    const back = () => { if (document.visibilityState === "visible") refresh(); };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, [refresh]);

  useEffect(() => {
    if (!me) return;
    api<Consultation>("/consultations", { method: "POST", body: JSON.stringify({ appointment_id: appointmentId }) })
      .then((x) => { show(x); return api<Patient>(`/patients/${x.patient_id}`); })
      .then(setPatient)
      .catch((e) => setError(e.message));
    if (me.role === "doctor") api<Tariff[]>("/tariffs").then(setTariffs).catch(() => {});
    api<StaffAppointment>(`/appointments/${appointmentId}`).then((a) => setPrep(a.nurse_prep ?? "")).catch(() => {});
  }, [appointmentId, me, show]);

  useEffect(() => {
    if (icdQ.trim().length < 2) { setIcdHits([]); return; }
    const t = setTimeout(() => api<Code[]>(`/icd10?q=${encodeURIComponent(icdQ)}`).then(setIcdHits), 200);
    return () => clearTimeout(t);
  }, [icdQ]);

  if (!c || !draft) return (<><StaffNav me={me} /><main>{error ? <p className="alert">{error}</p> : "Loading…"}</main></>);

  const signed = c.status === "signed";

  /** Save what is typed. Only "saved" when nothing is left over and no other screen changed anything. */
  async function save(): Promise<SaveResult> {
    setError(""); setMsg("");
    const bad = vitalsProblems(draft!.vitals);
    if (Object.keys(bad).length) {
      setError(`Please check the vitals: ${Object.values(bad).join(" ")}`);
      return "stopped";
    }
    const changed = notes.unsaved;
    const result = await notes.save(signed ? { amendment_reason: reason } : {});
    if (result === "stopped") return result;
    setMsg(changed ? `Saved (version ${notes.latest()!.version})` : "No changes");
    if (signed) setReason("");
    return result;
  }

  async function sign() {
    const result = await save();
    if (result === "stopped") return;
    setMsg("");
    if (result === "merged") {
      setError("Another screen changed these notes a moment ago. Read them again, then sign.");
      return;
    }
    try {
      notes.show(await api<Consultation>(`/consultations/${c!.id}/sign`, {
        method: "POST", body: JSON.stringify({ base_version: notes.latest()!.version }) }));
      setMsg("Signed. The patient has been sent their visit summary, and reception can now see the notes and bill.");
    } catch (e) { setError((e as Error).message); notes.refresh(); }
  }

  async function vitalsDone() {
    if ((await save()) === "stopped") return;
    setMsg("");
    try {
      await api(`/appointments/${appointmentId}/vitals-done`, { method: "POST" });
      setMsg("Done. The patient is waiting for the doctor, and the doctor can see these vitals.");
    } catch (e) { setError((e as Error).message); }
  }

  /** A plain-language starting point for the patient's summary, from what the doctor has filled in. */
  function summaryFromVisit() {
    const d = draft!;
    const parts: string[] = [];
    if (d.diagnoses.length) parts.push(`What we found: ${d.diagnoses.map((x) => x.description || x.code).join("; ")}.`);
    if (d.treatment_plan.trim()) parts.push(`What to do: ${d.treatment_plan.trim()}`);
    const meds = d.prescriptions.filter((r) => r.medicine.trim());
    if (meds.length) parts.push(`Medicine: ${meds.map(rxText).join("; ")}.`);
    if (d.sick_note_days) parts.push(`Sick note: ${d.sick_note_days} day${d.sick_note_days > 1 ? "s" : ""} off work.`);
    if (d.follow_up.trim()) parts.push(`Follow-up: ${d.follow_up.trim()}.`);
    return parts.join("\n");
  }

  return (
    <>
      <StaffNav me={me} />
      <main className="wide">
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
        {prep && !signed && <p className="notice"><strong>Have ready:</strong> {prep}</p>}
        {me && <SaveStatus me={me} state={notes.state} unsaved={notes.unsaved} checkVitals={notes.checkVitals} signed={signed} clashes={notes.clashes} news={notes.news}
          left={notes.left} onChoose={notes.choose} onSignedIn={notes.resume} onDismissNews={notes.dismissNews} onDismissLeft={notes.dismissLeft} />}
        {error && <p className="alert">{error}</p>}
        {msg && <p className="ok">{msg}</p>}

        <div className="consult-grid">
        <ClinicalPanel patientId={c.patient_id}
          onUse={isDoctor && !signed ? (rx) => set("prescriptions", (was) => [...was, { ...rx }]) : undefined} />
        {/* While it is being signed nothing can be typed, so nothing can be left out. */}
        <div inert={busy}>

        <section className="card">
          <h2>{isDoctor && Object.keys(c.vitals).length > 0 ? "Vitals (taken by the nurse)" : "Vitals"}</h2>
          <div className="row">
            {VITALS.map(([k, l, lo, hi]) => {
              const problem = vitalsProblems(draft.vitals)[k];
              return (
                <div key={k}><label htmlFor={`v-${k}`}>{l}</label>
                  <input id={`v-${k}`} type="number" step="any" min={lo} max={hi} value={draft.vitals[k] ?? ""}
                    aria-invalid={!!problem} aria-describedby={problem ? `v-${k}-err` : undefined}
                    style={problem ? { borderColor: "var(--alert)" } : undefined}
                    onChange={(e) => set("vitals", { ...draft.vitals, [k]: e.target.value === "" ? null : Number(e.target.value) })} />
                  {problem && <p id={`v-${k}-err`} className="error" style={{ margin: "0.25rem 0 0" }}>{problem}</p>}
                </div>
              );
            })}
          </div>
          <VitalsHints v={draft.vitals} />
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
              <h2>Consultation notes</h2>
              <p className="muted">Your notes about this visit. Reception reads them when billing; the patient doesn&apos;t see them.</p>
              <textarea aria-label="Consultation notes" rows={6} value={draft.notes} onChange={(e) => set("notes", e.target.value)} />
            </section>

            <section className="card">
              <h2>Treatment</h2>
              <label>Treatment plan</label>
              <textarea value={draft.treatment_plan} onChange={(e) => set("treatment_plan", e.target.value)} />
              <label>Prescriptions</label>
              {draft.prescriptions.map((r, i) => (
                <RxRow key={i} rx={r} allergies={patient?.allergies ?? []}
                  onChange={(x) => set("prescriptions", draft.prescriptions.map((y, j) => (j === i ? x : y)))}
                  onRemove={() => set("prescriptions", draft.prescriptions.filter((_, j) => j !== i))} />
              ))}
              <p><button className="secondary" onClick={() => set("prescriptions",
                [...draft.prescriptions, { medicine: "", dose: "", route: "Oral", frequency: "", duration: "", quantity: "", repeats: 0, instructions: "" }])}>
                Add medicine</button></p>
              <div className="row" style={{ alignItems: "flex-start" }}>
                <div><label>Sick note</label>
                  <select value={draft.sick_note_days ?? ""}
                    onChange={(e) => set("sick_note_days", e.target.value === "" ? null : Number(e.target.value))}>
                    <option value="">No sick note</option>
                    {[...new Set([...SICK_NOTE_DAYS, ...(draft.sick_note_days ? [draft.sick_note_days] : [])])].sort((a, b) => a - b)
                      .map((d) => <option key={d} value={d}>{d} day{d > 1 ? "s" : ""} off work</option>)}
                  </select></div>
                {!!draft.sick_note_days && (
                  <div><label>Off work from</label>
                    <select value={draft.sick_note_from === daysAgo(1) ? "yesterday" : draft.sick_note_from ? "pick" : "today"}
                      onChange={(e) => set("sick_note_from", e.target.value === "today" ? null
                        : e.target.value === "yesterday" ? daysAgo(1) : (draft.sick_note_from ?? daysAgo(2)))}>
                      <option value="today">Today</option>
                      <option value="yesterday">Yesterday</option>
                      <option value="pick">Another date…</option>
                    </select>
                    {draft.sick_note_from && draft.sick_note_from !== daysAgo(1) && (
                      <input type="date" style={{ marginTop: "0.4rem" }} max={iso(new Date())} value={draft.sick_note_from}
                        onChange={(e) => set("sick_note_from", e.target.value || null)} />
                    )}</div>
                )}
                {!!draft.sick_note_days && (
                  <div><label htmlFor="fitness">Fitness for work</label>
                    <select id="fitness" value={draft.sick_note_fitness}
                      onChange={(e) => set("sick_note_fitness", e.target.value as Consultation["sick_note_fitness"])}>
                      <option value="unfit">Totally unfit for work</option>
                      <option value="light_duty">Fit for lighter duties only</option>
                    </select>
                    <label style={{ fontWeight: 400, display: "flex", gap: "0.5rem", alignItems: "flex-start" }}>
                      <input type="checkbox" style={{ width: "auto", minHeight: 0, marginTop: "0.3rem" }}
                        checked={draft.sick_note_show_diagnosis}
                        onChange={(e) => set("sick_note_show_diagnosis", e.target.checked)} />
                      <span>Patient agrees to show the diagnosis on the certificate</span>
                    </label></div>
                )}
                <div><label>Follow-up</label>
                  <Choice ariaLabel="Follow-up" value={draft.follow_up} onChange={(v) => set("follow_up", v)} options={FOLLOW_UPS} />
                  {patient && /^In \d/.test(draft.follow_up) && (
                    <p style={{ margin: "0.4rem 0 0" }}><Link href={`/book?patient=${patient.id}&type=Follow-up`}>Book the follow-up now</Link></p>
                  )}</div>
              </div>
            </section>

            <ExpectedTests patientId={c.patient_id} visitId={c.id} />

            {patient && (
              <Documents title="Scans from this visit" staff emptyText="Nothing scanned in this visit yet. Scan the paper prescription or sick note so there is a copy on file."
                uploadExtra={{ consultation_id: c.id }} paths={{
                  list: `/patients/${patient.id}/documents?consultation_id=${c.id}`, upload: `/patients/${patient.id}/documents`,
                  file: (d) => `/documents/${d}/file`, remove: (d) => `/documents/${d}/remove`,
                }} />
            )}

            <section className="card">
              <h2>Billing</h2>
              <p className="muted">How reception should bill this visit. The items become the invoice when you sign.</p>
              <label>Bill to</label>
              <div className="chips" role="radiogroup" aria-label="Bill to">
                {(Object.keys(BILL_TO) as BillTo[]).map((b) => (
                  <button key={b} type="button" role="radio" aria-checked={draft.bill_to === b} aria-pressed={draft.bill_to === b}
                    onClick={() => set("bill_to", b)}>{BILL_TO[b]}</button>
                ))}
              </div>
              {draft.bill_to === "medical_aid" && patient && !patient.medical_aid_number && (
                <p className="error">This patient has no medical aid on file. Ask reception to scan their card.</p>
              )}
              <label htmlFor="billing-note">Message for reception about billing</label>
              <textarea id="billing-note" rows={3} placeholder="e.g. Chronic benefit, PMB condition, or patient asked not to claim"
                value={draft.billing_note} onChange={(e) => set("billing_note", e.target.value)} />
              <label htmlFor="procedures">Procedures done</label>
              <textarea id="procedures" rows={3} placeholder="e.g. Consultation, ECG, wound dressing, B12 injection"
                value={draft.procedures_note} onChange={(e) => set("procedures_note", e.target.value)} />
              <label>Price list codes (optional)</label>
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

        {isDoctor && (
          <section className="card">
            <h2>Summary for the patient</h2>
            <p className="muted">Sent to the patient&apos;s app and patient website when you sign. Write it in plain language.
              Left empty, it is made from the diagnosis, treatment, medicine and follow-up.</p>
            <textarea aria-label="Summary for the patient" rows={5} value={draft.patient_summary}
              onChange={(e) => set("patient_summary", e.target.value)} />
            <p><button type="button" className="small secondary" onClick={() => set("patient_summary", summaryFromVisit())}>
              Fill in from this visit</button></p>
          </section>
        )}

        <section className="card">
          {signed && isDoctor && (
            <><label>Reason for amending this signed record (required)</label>
              <input value={reason} onChange={(e) => setReason(e.target.value)} /></>
          )}
          {/* Repeated by the buttons, so a problem is seen without scrolling back up. */}
          {error && <p className="alert" role="alert">{error}</p>}
          {msg && <p className="ok" role="status">{msg}</p>}
          <p className="row">
            {(!signed || isDoctor) && <button onClick={run(save)} disabled={busy || (signed && !reason)}>
              {signed ? "Save amendment" : "Save"}</button>}
            {isDoctor && !signed && <button onClick={run(sign)} disabled={busy}>{busy ? "Working…" : "Sign and finish"}</button>}
            {!isDoctor && !signed && <button onClick={run(vitalsDone)} disabled={busy}>Vitals done: send to the doctor</button>}
          </p>
          {(signed || /^Done/.test(msg)) && <p><Link href="/reception">Back to today&apos;s patients</Link></p>}
          {!isDoctor && <p className="muted">Nurses record vitals and symptoms. The doctor completes the rest.</p>}
        </section>

        {isDoctor && <Referrals consultationId={c.id} saveNotes={async () => signed || (await save()) !== "stopped"} />}
        <section className="card">
          <h2>Tasks for this visit</h2>
          <VisitTasks appointmentId={appointmentId} />
          <AddTask appointmentId={appointmentId} />
        </section>
        </div>
        </div>
      </main>
    </>
  );
}


function RxRow({ rx, allergies, onChange, onRemove }: {
  rx: Prescription; allergies: string[]; onChange: (r: Prescription) => void; onRemove: () => void;
}) {
  const put = <K extends keyof Prescription>(k: K, v: Prescription[K]) => onChange({ ...rx, [k]: v });
  const clash = allergyClash(rx.medicine, allergies);
  return (
    <div className="rx">
      <div className="row">
        <div style={{ flex: "2 1 240px" }}><input aria-label="Medicine and strength" placeholder="Medicine and strength, e.g. Amoxicillin 500mg"
          value={rx.medicine} onChange={(e) => put("medicine", e.target.value)} /></div>
        <button className="small secondary" style={{ flex: "0 0 auto" }} onClick={onRemove}>Remove</button>
      </div>
      {clash && <p className="error" style={{ margin: "0.3rem 0" }}>Warning: the patient is allergic to {clash}.</p>}
      <div className="row" style={{ marginTop: "0.4rem", alignItems: "flex-start" }}>
        <div><Choice ariaLabel="Dose" placeholder="Dose…" value={rx.dose} onChange={(v) => put("dose", v)} options={RX_DOSES} /></div>
        <div><select aria-label="Route" value={rx.route ?? ""} onChange={(e) => put("route", e.target.value)}>
          <option value="">Route…</option>{RX_ROUTES.map((x) => <option key={x}>{x}</option>)}</select></div>
        <div><Choice ariaLabel="How often" placeholder="How often…" value={rx.frequency ?? ""} onChange={(v) => put("frequency", v)} options={RX_FREQUENCIES} /></div>
        <div><Choice ariaLabel="For how long" placeholder="For how long…" value={rx.duration ?? ""} onChange={(v) => put("duration", v)} options={RX_DURATIONS} /></div>
        <div style={{ flex: "0 1 110px" }}><input aria-label="Quantity" placeholder="Qty" value={rx.quantity ?? ""} onChange={(e) => put("quantity", e.target.value)} /></div>
        <div style={{ flex: "0 1 130px" }}><select aria-label="Repeats" value={rx.repeats ?? 0} onChange={(e) => put("repeats", Number(e.target.value))}>
          {[0, 1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n === 0 ? "No repeats" : `${n} repeat${n > 1 ? "s" : ""}`}</option>)}</select></div>
      </div>
      <div style={{ marginTop: "0.4rem" }}>
        <Choice ariaLabel="Instructions" placeholder="Extra instructions (optional)…" value={rx.instructions}
          onChange={(v) => put("instructions", v)} options={RX_INSTRUCTIONS} />
      </div>
    </div>
  );
}

/** BMI from weight and height, and a nudge when a vital sign is outside the usual range. */
function VitalsHints({ v }: { v: Record<string, number | null> }) {
  const notes: string[] = [];
  const w = v.weight_kg, h = v.height_cm;
  let bmi = "";
  if (w && h) {
    const b = w / (h / 100) ** 2;
    bmi = `BMI ${b.toFixed(1)} (${b < 18.5 ? "underweight" : b < 25 ? "healthy" : b < 30 ? "overweight" : "obese"})`;
  }
  if ((v.bp_systolic ?? 0) >= 180 || (v.bp_diastolic ?? 0) >= 110) notes.push("Blood pressure very high");
  else if ((v.bp_systolic ?? 0) >= 140 || (v.bp_diastolic ?? 0) >= 90) notes.push("Blood pressure raised (140/90 or more)");
  if (v.spo2 != null && v.spo2 < 92) notes.push("Low oxygen saturation");
  if (v.temperature_c != null && v.temperature_c >= 38) notes.push("Fever");
  if (v.pulse != null && (v.pulse > 100 || v.pulse < 50)) notes.push(v.pulse > 100 ? "Fast pulse" : "Slow pulse");
  if (v.glucose_mmol != null && (v.glucose_mmol >= 11.1 || v.glucose_mmol < 4)) notes.push(v.glucose_mmol < 4 ? "Low glucose" : "High glucose");
  if (!bmi && !notes.length) return null;
  return (
    <p style={{ marginBottom: 0 }}>
      {bmi && <span className="pill" style={{ marginRight: 6 }}>{bmi}</span>}
      {notes.map((n) => <span key={n} className="pill s-rejected" style={{ marginRight: 6 }}>{n}</span>)}
    </p>
  );
}
