"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, formatDate, rxLine, type Consultation, type Patient } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

type Practice = { name: string; bhf_practice_number: string | null };
type Doc = "summary" | "sick_note" | "prescription";

/** Printable practice documents generated from the consultation (spec 4.8).
 *  Only signed consultations can be printed as official documents. */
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
  const header = (
    <div style={{ borderBottom: "2px solid var(--brand)", marginBottom: "1.5rem" }}>
      <h2 style={{ margin: 0 }}>{practice.name}</h2>
      <p className="muted">Practice no. {practice.bhf_practice_number ?? "not set"}. {c.practitioner_name}</p>
    </div>
  );
  const sig = (
    <div style={{ marginTop: "3rem" }}>
      <p>______________________________</p>
      <p>{c.practitioner_name}<br />{today}</p>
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
            <p><strong>Patient:</strong> {p.first_name} {p.last_name}, ID {p.id_number ?? "not captured"}, born {formatDate(p.date_of_birth)}</p>
            {p.allergies.length > 0 && <p><strong>Allergies:</strong> {p.allergies.join(", ")}</p>}
            <ol>
              {c.prescriptions.map((r, i) => (
                <li key={i}><strong>{r.medicine}</strong>{rxLine({ ...r, medicine: "" }) ? ` — ${rxLine({ ...r, medicine: "" })}` : ""}
                  {r.quantity ? `. Quantity: ${r.quantity}` : ""}{r.repeats ? `. Repeats: ${r.repeats}` : ""}
                  {r.instructions ? `. ${r.instructions}` : ""}</li>
              ))}
            </ol>
            {sig}
          </>
        )}
        {doc === "sick_note" && c.sick_note_days && (
          <>
            <h3>Medical certificate</h3>
            <p>This is to certify that I examined <strong>{p.first_name} {p.last_name}</strong>
              {p.id_number ? ` (ID ${p.id_number})` : ""} on {today}.</p>
            <p>In my opinion they are unfit for work for <strong>{c.sick_note_days} day{c.sick_note_days > 1 ? "s" : ""}</strong>
              {" "}from {formatDate(offFrom.toISOString())}
              {(c.sick_note_days ?? 0) > 1 ? ` to ${formatDate(offTo.toISOString())}` : ""}, both days included.</p>
            <p className="muted">The diagnosis is not shown, to protect the patient&apos;s privacy, unless they ask for it.</p>
            {sig}
          </>
        )}
      </article>
    </>
  );
}
