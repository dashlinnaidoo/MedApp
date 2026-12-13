"use client";

import { useEffect, useState } from "react";
import StaffNav from "../../StaffNav";
import Link from "next/link";
import { api } from "@/lib/api";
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

export default function RegisterPatient() {
  const me = useStaff();
  const [form, setForm] = useState<Record<string, string>>({ contact_channel: "sms" });
  // /patients/new?guardian=<id> registers a dependant (child, elderly parent) of that patient.
  useEffect(() => {
    const g = new URLSearchParams(window.location.search).get("guardian");
    if (g) setForm((f) => ({ ...f, guardian_patient_id: g, contact_channel: "proxy" }));
  }, []);
  const [consent, setConsent] = useState(false);
  const [result, setResult] = useState<Created | null>(null);
  const [error, setError] = useState("");
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    const body = Object.fromEntries(Object.entries(form).filter(([, v]) => v !== ""));
    try {
      const created = await api<Created>("/patients", {
        method: "POST",
        body: JSON.stringify({ ...body, popia_consent: consent }),
      });
      setResult(created);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const needsProxy = form.contact_channel === "proxy";

  return (
    <>
      <StaffNav me={me} />
      <main style={{ maxWidth: 720 }}>
        <h1>{form.guardian_patient_id ? "Register a dependant" : "Register a patient"}</h1>
        <p className="muted">
          For patients who can&apos;t register themselves, for example those without a phone or internet.
        </p>
        {result ? (
          <div className="card">
            <p className="ok">Registered {result.patient.first_name} {result.patient.last_name}.</p>
            <p className="row">
              <Link href={`/book?patient=${result.patient.id}`}><button>Book an appointment</button></Link>
              <Link href={`/patients/${result.patient.id}`}><button className="secondary">Open profile</button></Link>
            </p>
            {result.possible_duplicates.length > 0 && (
              <p className="error">
                Possible duplicate: {result.possible_duplicates.map((d) =>
                  `${d.first_name} ${d.last_name} (${d.date_of_birth})`).join(", ")}. Please check before booking.
              </p>
            )}
            <button className="secondary" onClick={() => { setResult(null); setForm({ contact_channel: "sms" }); }}>
              Register another
            </button>
          </div>
        ) : (
          <form className="card" onSubmit={submit}>
            <label>First name</label><input required onChange={set("first_name")} />
            <label>Last name</label><input required onChange={set("last_name")} />
            <label>Date of birth</label><input type="date" required onChange={set("date_of_birth")} />
            <label>ID or passport number</label><input onChange={set("id_number")} />
            <label>Mobile number (optional)</label><input type="tel" onChange={set("mobile_number")} />

            <label>How should we contact them?</label>
            <select value={form.contact_channel} onChange={set("contact_channel")}>
              {CHANNELS.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>

            <fieldset style={{ border: 0, padding: 0, marginTop: "1rem" }}>
              <legend><strong>Next of kin / caregiver {needsProxy ? "(required)" : "(optional)"}</strong></legend>
              <label>Name</label><input required={needsProxy} onChange={set("proxy_name")} />
              <label>Mobile</label><input type="tel" required={needsProxy} onChange={set("proxy_mobile")} />
              <label>Relationship</label><input onChange={set("proxy_relationship")} />
            </fieldset>

            <label>Medical aid scheme</label><input onChange={set("medical_aid_scheme")} />
            <label>Medical aid number</label><input onChange={set("medical_aid_number")} />
            <label>Dependant code</label><input onChange={set("dependant_code")} />

            <label style={{ fontWeight: 400 }}>
              <input type="checkbox" style={{ width: "auto", marginRight: 8 }}
                checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              The patient has given consent (POPIA) for the practice to process their information.
            </label>
            {error && <p className="error">{error}</p>}
            <p><button type="submit">Register</button></p>
          </form>
        )}
      </main>
    </>
  );
}
