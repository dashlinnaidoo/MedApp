"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { benefitWords } from "../BenefitChecks";
import { api, formatDate, formatDay, rxLine, type Prescription } from "@/lib/api";
import { allergyClash } from "@/lib/allergies";
import type { ClinicalSummary, Medicine } from "@/lib/visitFlow";

const DOCUMENT: Record<string, string> = { medical_aid_card: "Medical aid card", prescription: "Prescription", sick_note: "Sick note",
  lab_report: "Lab report", radiology_report: "Radiology report" };

/** What came before, beside the notes. "Use again" copies a medicine into today's prescription. */
export default function ClinicalPanel({ patientId, onUse }: { patientId: string; onUse?: (rx: Prescription) => void }) {
  const [s, setS] = useState<ClinicalSummary | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(true);
  // Beside the notes on a wide screen; folded away above them on a tablet.
  useEffect(() => { setOpen(window.matchMedia("(min-width: 1200px)").matches); }, []);
  useEffect(() => {
    api<ClinicalSummary>(`/patients/${patientId}/clinical-summary`).then(setS)
      .catch(() => setError("The patient's history couldn't be loaded. Open their page before you prescribe."));
  }, [patientId]);

  const now = s?.medicines.filter((m) => m.state !== "past") ?? [];
  const past = s?.medicines.filter((m) => m.state === "past") ?? [];
  return (
    <aside className="card history-panel" aria-label="Patient history">
      <button className="link panel-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"} patient history</button>
      {open && (<>
        {error && <p className="alert" role="alert">{error}</p>}
        {!s && !error && <p className="muted">Loading…</p>}
        {s && (<>
          <h3>Allergies</h3>
          <p>{s.allergies.length ? <strong className="error">{s.allergies.join(", ")}</strong> : "None recorded"}</p>
          {s.chronic_conditions.length > 0 && <><h3>Chronic conditions</h3><p>{s.chronic_conditions.join(", ")}</p></>}

          <h3>Medicine now</h3>
          {now.length === 0 && <p className="muted">None that we know of.</p>}
          {now.map((m) => <MedicineRow key={m.prescription.medicine} m={m} allergies={s.allergies} onUse={onUse} />)}
          {past.length > 0 && (
            <details open={now.length === 0}><summary>Earlier medicine ({past.length})</summary>
              {past.map((m) => <MedicineRow key={m.prescription.medicine} m={m} allergies={s.allergies} onUse={onUse} />)}</details>
          )}

          <h3>Latest results</h3>
          {s.results.length === 0 && <p className="muted">None yet.</p>}
          <ul className="history">
            {s.results.map((r) => {
              const flagged = r.values.filter((v) => v.flag);
              return (
                <li key={r.id}><strong>{r.title}</strong>{" "}
                  <span className={`pill ${r.finding === "normal" ? "s-completed" : r.finding === "urgent" ? "s-rejected" : "s-pending"}`}>
                    {r.finding === "normal" ? "Normal" : r.finding === "urgent" ? "Urgent" : "Abnormal"}</span>
                  <div>{r.kind === "radiology" ? r.impression : flagged.map((v) => `${v.name} ${v.value} ${v.unit} (${v.flag})`).join(", ")}</div>
                  <div className="muted">{formatDay(r.taken_on)}{!r.reviewed_at && ", not reviewed yet"}</div></li>
              );
            })}
          </ul>
          {s.results.length > 0 && <Link href={`/patients/${patientId}#results`}>All results</Link>}

          <h3>Last visits</h3>
          {s.visits.length === 0 && <p className="muted">This is the first visit here.</p>}
          <ul className="history">
            {s.visits.map((v) => (
              <li key={v.consultation_id}><strong>{v.diagnoses.map((d) => d.description || d.code).join("; ") || v.reason || "No diagnosis"}</strong>
                <div className="muted">{formatDate(v.seen_on)}, {v.doctor_name}</div></li>
            ))}
          </ul>

          {s.documents.length > 0 && <><h3>Documents</h3>
            <ul className="history">{s.documents.map((d) => (
              <li key={d.id}>{DOCUMENT[d.kind] ?? d.kind}{d.title && `: ${d.title}`}<div className="muted">{formatDate(d.created_at)}</div></li>))}</ul></>}
          {s.benefits && <><h3>Medical aid benefits</h3>
            <p>{benefitWords(s.benefits)} {s.benefits.benefits}<br /><span className="muted">Checked {formatDate(s.benefits.checked_at)}</span></p></>}
          <p><Link href={`/patients/${patientId}`}>Open the whole file</Link></p>
        </>)}
      </>)}
    </aside>
  );
}

function MedicineRow({ m, allergies, onUse }: { m: Medicine; allergies: string[]; onUse?: (rx: Prescription) => void }) {
  const [used, setUsed] = useState(false);
  const clash = allergyClash(m.prescription.medicine, allergies);
  const until = m.state === "unknown" ? "length not written on the script"
    : m.until ? `${m.state === "past" ? "until" : "lasts until"} ${formatDay(m.until)}` : "";
  return (
    <div className="med">
      <div><strong>{rxLine(m.prescription)}</strong>
        <div className="muted">{formatDay(m.prescribed_on)}{until && `, ${until}`}</div>
        {clash && <div className="error">Allergic to {clash}</div>}</div>
      {onUse && <button className="small secondary" aria-label={`Use ${m.prescription.medicine} again`}
        onClick={() => { onUse(m.prescription); setUsed(true); }}>{used ? "Added" : "Use again"}</button>}
    </div>
  );
}
