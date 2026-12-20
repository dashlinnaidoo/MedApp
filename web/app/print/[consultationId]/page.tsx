"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, formatDate, formatTime, rxLine, type Consultation, type Patient, type Practice } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

type Doc = "summary" | "sick_note" | "prescription";

/** Printable practice documents generated from the consultation (spec 4.8).
 *  Only signed consultations can be printed as official documents.
 *  Prescriptions follow Medicines and Related Substances Act regulation 33(3);
 *  medical certificates follow HPCSA ethical rule 16. Anything the law needs
 *  that hasn't been captured is highlighted so it can be filled in first. */

function ageOn(dob: string, on: Date) {
  const b = new Date(`${dob}T12:00:00`);
  let age = on.getFullYear() - b.getFullYear();
  if (on.getMonth() < b.getMonth() || (on.getMonth() === b.getMonth() && on.getDate() < b.getDate())) age--;
  return age;
}

/** "Dr Thandi Dlamini" -> "T. DLAMINI" (HPCSA rule 16: initials and surname in block letters). */
function blockName(full: string) {
  const parts = full.replace(/^(dr|sr|prof|mr|mrs|ms)\.?\s+/i, "").trim().split(/\s+/);
  if (parts.length === 0 || !parts[0]) return full.toUpperCase();
  const surname = parts.pop()!;
  return [...parts.map((x) => `${x[0]}.`), surname].join(" ").toUpperCase();
}

function Missing({ what }: { what: string }) {
  return <span className="missing">{what} not captured</span>;
}
export default function PrintDocuments() {
  const { consultationId } = useParams<{ consultationId: string }>();
  const me = useStaff();
  const [c, setC] = useState<Consultation | null>(null);
  const [p, setP] = useState<Patient | null>(null);
  const [practice, setPractice] = useState<Practice | null>(null);
  const [doc, setDoc] = useState<Doc>("summary");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!me) return;
    api<Practice>("/practice").then(setPractice);
    api<Consultation>(`/consultations/${consultationId}`)
      .then((x) => { setC(x); return api<Patient>(`/patients/${x.patient_id}`); })
      .then(setP).catch((e) => setError(e.message));
  }, [consultationId, me]);

  if (error) return <main><p className="alert">{error}</p></main>;
  if (!c || !p || !practice) return <main>Loading…</main>;

  const today = formatDate(c.signed_at ?? c.created_at);
  // Sick note: from the chosen start date (e.g. booked off since yesterday), else the consult day.
  const offFrom = c.sick_note_from ? new Date(`${c.sick_note_from}T12:00:00`) : new Date(c.signed_at ?? c.created_at);
  const offTo = new Date(offFrom.getTime() + Math.max((c.sick_note_days ?? 1) - 1, 0) * 86400000);
  const seen = new Date(c.created_at);
  const qualification = c.practitioner_qualification;
  const regNo = c.practitioner_hpcsa_number;
  const missing = [
    !practice.address && "practice address",
    !practice.bhf_practice_number && "practice number",
    !regNo && "prescriber's HPCSA number",
    !qualification && "prescriber's qualification",
  ].filter(Boolean) as string[];
  const patientMissing = doc === "prescription"
    ? [!p.id_number && "patient ID number", !p.address && "patient address", !p.sex && "patient sex"].filter(Boolean) as string[]
    : [];

  const header = (
    <div style={{ borderBottom: "2px solid var(--primary)", marginBottom: "1.5rem", paddingBottom: "0.5rem" }}>
      <h2 style={{ margin: 0 }}>{practice.name}</h2>
      <p style={{ margin: "0.25rem 0 0" }}>{practice.address ?? <Missing what="Practice address" />}</p>
      <p className="muted" style={{ margin: 0 }}>
        {[practice.phone && `Tel ${practice.phone}`, practice.email].filter(Boolean).join(" · ")}
        {(practice.phone || practice.email) && <br />}
        Practice no. {practice.bhf_practice_number ?? <Missing what="Practice number" />}
      </p>
    </div>
  );
  const sig = (
    <div style={{ marginTop: "3rem" }}>
      <p style={{ margin: 0 }}>______________________________</p>
      <p style={{ margin: "0.25rem 0 0" }}><strong>{blockName(c.practitioner_name)}</strong><br />
        {qualification ?? <Missing what="Qualification" />}<br />
        HPCSA reg. no. {regNo ?? <Missing what="HPCSA number" />}<br />
        Date issued: {today}</p>
    </div>
  );

  return (
    <>
      <div className="no-print" style={{ maxWidth: 720, margin: "1rem auto" }}>
        <div className="tabs">
          <button className={doc === "summary" ? "" : "secondary"} onClick={() => setDoc("summary")}>Consultation summary</button>
          <button className={doc === "prescription" ? "" : "secondary"} onClick={() => setDoc("prescription")}
            disabled={c.prescriptions.length === 0}>Prescription</button>
          <button className={doc === "sick_note" ? "" : "secondary"} onClick={() => setDoc("sick_note")}
            disabled={!c.sick_note_days}>Sick note</button>
          <button onClick={() => window.print()} disabled={c.status !== "signed"}>Print</button>
        </div>
        {c.status !== "signed" && <p className="alert">The doctor must sign the consultation before documents can be printed.</p>}
        {[...missing, ...patientMissing].length > 0 && (
          <p className="notice">Still needed for a legally complete document: {[...missing, ...patientMissing].join(", ")}.
            {missing.length > 0 && " The practice manager adds practice and registration details under Practice and staff."}
            {patientMissing.length > 0 && " Reception adds patient details on the patient's page."}</p>
        )}
      </div>

      <article className="printable">
        {header}
        {doc === "summary" && (
          <>
            <h3>Consultation summary</h3>
            <p><strong>Patient:</strong> {p.first_name} {p.last_name}, born {formatDate(p.date_of_birth)}</p>
            <p><strong>Date:</strong> {today}</p>
            <p><strong>Diagnosis:</strong> {c.diagnoses.map((d) => `${d.description} (${d.code})`).join("; ")}</p>
            {c.treatment_plan && <p><strong>Treatment:</strong> {c.treatment_plan}</p>}
            {c.follow_up && <p><strong>Follow-up:</strong> {c.follow_up}</p>}
          </>
        )}
        {doc === "prescription" && (
          <>
            <h3>Prescription</h3>
            <dl className="doc-meta">
              <dt>Patient</dt><dd>{p.first_name} {p.last_name}</dd>
              <dt>ID number</dt><dd>{p.id_number ?? <Missing what="ID number" />}</dd>
              <dt>Age and sex</dt><dd>{ageOn(p.date_of_birth, seen)} years, {p.sex ?? <Missing what="Sex" />}</dd>
              <dt>Address</dt><dd>{p.address ?? <Missing what="Address" />}</dd>
              <dt>Date</dt><dd>{today}</dd>
              {p.allergies.length > 0 && <><dt>Allergies</dt><dd><strong>{p.allergies.join(", ")}</strong></dd></>}
            </dl>
            <ol>
              {c.prescriptions.map((r, i) => (
                <li key={i} style={{ marginBottom: "0.5rem" }}><strong>{r.medicine}</strong>{rxLine({ ...r, medicine: "" }) ? ` — ${rxLine({ ...r, medicine: "" })}` : ""}
                  {`. Quantity: ${r.quantity || "as directed"}`}{`. Repeats: ${r.repeats ?? 0}`}
                  {r.instructions ? `. ${r.instructions}` : ""}</li>
              ))}
            </ol>
            {sig}
          </>
        )}
        {doc === "sick_note" && c.sick_note_days && (
          <>
            <h3>Medical certificate</h3>
            <p>I, <strong>{c.practitioner_name}</strong>, certify that I personally examined{" "}
              <strong>{p.first_name} {p.last_name}</strong>{p.id_number ? ` (ID ${p.id_number})` : ""} on{" "}
              {formatDate(c.created_at)} at {formatTime(c.created_at)}.</p>
            <p>Based on that examination, in my opinion they are{" "}
              <strong>{c.sick_note_fitness === "light_duty" ? "fit for lighter duties only" : "totally unfit for work"}</strong>{" "}
              for <strong>{c.sick_note_days} day{c.sick_note_days > 1 ? "s" : ""}</strong>, from {formatDate(offFrom.toISOString())}
              {(c.sick_note_days ?? 0) > 1 ? ` to ${formatDate(offTo.toISOString())}` : ""}, both days included.</p>
            {c.sick_note_show_diagnosis && c.diagnoses.length > 0
              ? <p><strong>Nature of illness</strong> (shown with the patient&apos;s consent): {c.diagnoses.map((d) => d.description).join("; ")}</p>
              : <p className="muted">The nature of the illness is not shown, to protect the patient&apos;s privacy.</p>}
            {sig}
          </>
        )}
      </article>
    </>
  );
}
