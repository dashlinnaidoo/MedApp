"use client";

import { useEffect, useState } from "react";
import { api, formatWhen } from "@/lib/api";
import type { FormResponse } from "@/lib/beforeVisit";

/** What the patient answered on the practice's forms. Doctors and nurses only. */
export default function FormAnswers({ patientId }: { patientId: string }) {
  const [rows, setRows] = useState<FormResponse[]>([]);
  useEffect(() => { api<FormResponse[]>(`/patients/${patientId}/form-responses`).then(setRows).catch(() => {}); }, [patientId]);
  if (!rows.length) return null;
  return (
    <section className="card">
      <h2>Forms the patient filled in</h2>
      {rows.map((r, i) => (
        <details key={r.id} open={i === 0} className="rx">
          <summary><strong>{r.title}</strong> <span className="muted">{formatWhen(r.submitted_at)}</span></summary>
          {r.on_paper ? <p>Filled in on paper. {r.signed_name} recorded it.</p> : (<>
            <table className="lab"><tbody>{r.answers.map((a, n) => <tr key={n}><td>{a.question}</td><td><strong>{a.answer}</strong></td></tr>)}</tbody></table>
            <p className="muted" style={{ marginBottom: 0 }}>Signed by {r.signed_name}</p></>)}
        </details>
      ))}
    </section>
  );
}
