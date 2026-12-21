"use client";

import { useEffect, useState } from "react";
import StaffNav from "../../StaffNav";
import Choice from "../../Choice";
import Link from "next/link";
import { api, formatDate, type Patient } from "@/lib/api";
import {
  CHRONIC_CONDITIONS, COMMON_ALLERGIES, DEPENDANT_CODES, MEDICAL_AID_PLANS, MEDICAL_AID_SCHEMES,
  RELATIONSHIPS, SEXES,
} from "@/lib/options";
import { parseSaId } from "@/lib/saId";
import { useStaff } from "@/lib/useStaff";

type Created = {
  patient: { id: string; first_name: string; last_name: string };
  possible_duplicates: { id: string; first_name: string; last_name: string; date_of_birth: string }[];
};

const CHANNELS = [
  { value: "app", label: "MediFlow app (smartphone)" },
  { value: "sms", label: "SMS (any cellphone)" },
  { value: "whatsapp", label: "WhatsApp" },
  { value: "email", label: "Email" },
  { value: "proxy", label: "Via a family member or caregiver" },
  { value: "in_person", label: "No phone: print cards at reception" },
];

const ID_TYPES = [
  { value: "sa_id", label: "South African ID" },
  { value: "passport", label: "Passport" },
  { value: "permit", label: "Asylum or refugee permit" },
];

const START = { contact_channel: "sms", id_type: "sa_id" };

export default function RegisterPatient() {
  const me = useStaff();
  const [form, setForm] = useState<Record<string, string>>(START);
  // /patients/new?guardian=<id> registers a dependant (child, elderly parent) of that patient.
  useEffect(() => {
    const g = new URLSearchParams(window.location.search).get("guardian");
    if (g) setForm((f) => ({ ...f, guardian_patient_id: g, contact_channel: "proxy" }));
  }, []);
  const [allergies, setAllergies] = useState<string[]>([]);
  const [chronic, setChronic] = useState<string[]>([]);
  const [consent, setConsent] = useState(false);
  const [result, setResult] = useState<Created | null>(null);
  const [dupes, setDupes] = useState<Patient[]>([]);
  const [error, setError] = useState("");
  const put = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => put(k, e.target.value);

  // SA ID numbers carry the date of birth and sex, so fill those in and check the number.
  const isSaId = form.id_type === "sa_id";
  const idDigits = (form.id_number ?? "").replace(/\s/g, "");
  const saInfo = isSaId ? parseSaId(idDigits) : null;
  const idProblem = isSaId && idDigits.length > 0 && !saInfo
    ? (idDigits.length === 13 ? "This ID number doesn't pass the check digit. Please check it." : "An SA ID number has 13 digits.")
    : "";
  useEffect(() => {
    if (saInfo) setForm((f) => ({ ...f, date_of_birth: saInfo.dateOfBirth, sex: saInfo.sex }));
  }, [saInfo?.dateOfBirth, saInfo?.sex]); // eslint-disable-line react-hooks/exhaustive-deps

  // Look for an existing file while typing, before anything is saved.
  useEffect(() => {
    const q = new URLSearchParams();
    if (idDigits.length >= 6) q.set("id_number", idDigits);
    if (form.first_name && form.last_name && form.date_of_birth) {
      q.set("first_name", form.first_name.trim()); q.set("last_name", form.last_name.trim());
      q.set("date_of_birth", form.date_of_birth);
    }
    if ([...q.keys()].length === 0) { setDupes([]); return; }
    const t = setTimeout(() => {
      api<Patient[]>(`/patients/duplicates?${q}`).then(setDupes).catch(() => setDupes([]));
    }, 400);
    return () => clearTimeout(t);
  }, [idDigits, form.first_name, form.last_name, form.date_of_birth]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    const { id_type: _ignored, ...rest } = form; // eslint-disable-line @typescript-eslint/no-unused-vars
    const body = Object.fromEntries(Object.entries(rest).filter(([, v]) => v !== ""));
    try {
      const created = await api<Created>("/patients", {
        method: "POST",
        body: JSON.stringify({ ...body, allergies, chronic_conditions: chronic, popia_consent: consent }),
      });
      setResult(created);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const toggle = (list: string[], setList: (l: string[]) => void, v: string) =>
    setList(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const needsProxy = form.contact_channel === "proxy";
  const plans = MEDICAL_AID_PLANS[form.medical_aid_scheme ?? ""] ?? [];
  const onAid = !!form.medical_aid_scheme;

  return (
    <>
      <StaffNav me={me} />
      <main style={{ maxWidth: 760 }}>
        <h1>{form.guardian_patient_id ? "Register a dependant" : "Register a patient"}</h1>
        <p className="muted">
          For patients who can&apos;t register themselves, for example those without a phone or internet.
        </p>
        {result ? (
          <div className="card">
            <p className="ok">Registered {result.patient.first_name} {result.patient.last_name}.</p>
            {!consent && <p className="notice">Consent isn&apos;t recorded yet. Ask for it as soon as the patient can give it, then record it on their profile.</p>}
            <p className="row">
              <Link href={`/book?patient=${result.patient.id}`}><button>Book an appointment</button></Link>
              <Link href={`/patients/${result.patient.id}`}><button className="secondary">Open profile</button></Link>
            </p>
            <button className="secondary" onClick={() => {
              setResult(null); setForm(START); setAllergies([]); setChronic([]); setConsent(false);
            }}>Register another</button>
          </div>
        ) : (
          <form className="card" onSubmit={submit}>
            <div className="row">
              <div><label>ID type</label>
                <select value={form.id_type} onChange={set("id_type")}>
                  {ID_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                </select></div>
              <div><label>{isSaId ? "SA ID number" : "Document number"}</label>
                <input value={form.id_number ?? ""} onChange={set("id_number")}
                  inputMode={isSaId ? "numeric" : "text"} maxLength={isSaId ? 13 : 30} /></div>
            </div>
            {idProblem && <p className="error">{idProblem}</p>}
            {saInfo && <p className="ok">Date of birth and sex filled in from the ID number.</p>}

            <div className="row">
              <div><label>First name</label><input required value={form.first_name ?? ""} onChange={set("first_name")} /></div>
              <div><label>Last name</label><input required value={form.last_name ?? ""} onChange={set("last_name")} /></div>
            </div>
            <div className="row">
              <div><label>Date of birth</label>
                <input type="date" required value={form.date_of_birth ?? ""} onChange={set("date_of_birth")} /></div>
              <div><label>Sex</label>
                <select value={form.sex ?? ""} onChange={set("sex")}>
                  <option value="">Not recorded</option>
                  {SEXES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                </select></div>
            </div>

            {dupes.length > 0 && (
              <div className="alert">
                <strong>This patient may already have a file.</strong>
                {dupes.map((d) => (
                  <p key={d.id} style={{ margin: "0.3rem 0" }}>
                    <Link href={`/patients/${d.id}`}>{d.first_name} {d.last_name}</Link>, born {formatDate(d.date_of_birth)}
                    {d.id_number ? `, ID ${d.id_number}` : ""}
                  </p>
                ))}
                Open the existing file instead of registering again.
              </div>
            )}

            <div className="row">
              <div><label>Mobile number (optional)</label><input type="tel" onChange={set("mobile_number")} /></div>
              <div><label>Email (optional)</label><input type="email" onChange={set("email")} /></div>
            </div>
            <label>Address (optional)</label><input onChange={set("address")} />

            <label>How should we contact them?</label>
            <select value={form.contact_channel} onChange={set("contact_channel")}>
              {CHANNELS.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>

            <fieldset style={{ border: 0, padding: 0, marginTop: "1rem" }}>
              <legend><strong>Next of kin / caregiver {needsProxy ? "(required)" : "(optional)"}</strong></legend>
              <div className="row">
                <div><label>Name</label><input required={needsProxy} onChange={set("proxy_name")} /></div>
                <div><label>Mobile</label><input type="tel" required={needsProxy} onChange={set("proxy_mobile")} /></div>
                <div><label>Relationship</label>
                  <Choice ariaLabel="Relationship" value={form.proxy_relationship ?? ""}
                    onChange={(v) => put("proxy_relationship", v)} options={RELATIONSHIPS} other={false} /></div>
              </div>
            </fieldset>

            <fieldset style={{ border: 0, padding: 0, marginTop: "1rem" }}>
              <legend><strong>Medical aid</strong></legend>
              <div className="row">
                <div><label>Scheme</label>
                  <Choice ariaLabel="Medical aid scheme" value={form.medical_aid_scheme ?? ""}
                    placeholder="None (private / cash)" onChange={(v) => put("medical_aid_scheme", v)}
                    options={MEDICAL_AID_SCHEMES} /></div>
                <div><label>Plan</label>
                  <input list="plans" disabled={!onAid} value={form.medical_aid_plan ?? ""} onChange={set("medical_aid_plan")}
                    placeholder={plans.length ? "Pick or type" : ""} />
                  <datalist id="plans">{plans.map((p) => <option key={p} value={p} />)}</datalist></div>
              </div>
              <div className="row">
                <div><label>Membership number</label><input disabled={!onAid} onChange={set("medical_aid_number")} /></div>
                <div><label>Dependant code</label>
                  <select disabled={!onAid} value={form.dependant_code ?? ""} onChange={set("dependant_code")}>
                    <option value="">Choose…</option>
                    {DEPENDANT_CODES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                  </select></div>
              </div>
            </fieldset>

            <label>Allergies</label>
            <div className="chips">
              {COMMON_ALLERGIES.map((a) => (
                <button type="button" key={a} aria-pressed={allergies.includes(a)}
                  onClick={() => toggle(allergies, setAllergies, a)}>{a}</button>
              ))}
            </div>
            <label>Chronic conditions</label>
            <div className="chips">
              {CHRONIC_CONDITIONS.map((c) => (
                <button type="button" key={c} aria-pressed={chronic.includes(c)}
                  onClick={() => toggle(chronic, setChronic, c)}>{c}</button>
              ))}
            </div>

            <label style={{ fontWeight: 400, marginTop: "1.25rem" }}>
              <input type="checkbox" style={{ width: "auto", marginRight: 8 }}
                checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              The patient has given consent (POPIA) for the practice to process their information.
            </label>
            {!consent && <p className="muted" style={{ margin: "0.3rem 0" }}>Leave this empty only if they can&apos;t consent now, for example in an emergency.</p>}
            {error && <p className="error">{error}</p>}
            <p><button type="submit" disabled={!!idProblem}>Register</button></p>
          </form>
        )}
      </main>
    </>
  );
}
