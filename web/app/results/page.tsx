"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import PatientPicker from "../PatientPicker";
import StaffNav from "../StaffNav";
import { CLINICAL, api, formatDate, type Result } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

/*
 * The doctor's results inbox: everything not yet reviewed, then the latest
 * results across the practice. Each one opens the patient's file at their
 * results, where a doctor can see trends and share a result with the patient.
 */

function FindingPill({ f }: { f: Result["finding"] }) {
  const cls = f === "normal" ? "s-completed" : f === "urgent" ? "s-rejected" : "s-pending";
  return <span className={`pill ${cls}`}>{f === "normal" ? "Normal" : f === "urgent" ? "Urgent" : "Abnormal"}</span>;
}

function summary(r: Result) {
  if (r.kind === "radiology") return r.impression;
  const bad = r.values.filter((v) => v.flag);
  return bad.length ? bad.map((v) => `${v.name} ${v.value} ${v.unit} (${v.flag})`).join(", ") : "All in range";
}

export default function ResultsInbox() {
  const me = useStaff();
  const router = useRouter();
  const [todo, setTodo] = useState<Result[] | null>(null);
  const [recent, setRecent] = useState<Result[]>([]);
  const [error, setError] = useState("");
  const isDoctor = me?.role === "doctor" || me?.role === "system_admin";

  const load = useCallback(() => {
    api<Result[]>("/results/unreviewed").then(setTodo).catch((e) => setError(e.message));
    api<Result[]>("/results/recent?limit=40").then(setRecent).catch(() => {});
  }, []);
  useEffect(() => { if (me && (CLINICAL.includes(me.role) || me.role === "system_admin")) load(); }, [me, load]);

  async function review(id: string) {
    try { await api(`/results/${id}/review`, { method: "POST" }); load(); }
    catch (e) { setError((e as Error).message); }
  }

  const row = (r: Result, withReview: boolean) => (
    <tr key={r.id} className={`stripe s-${r.finding === "normal" ? "completed" : r.finding === "urgent" ? "no_show" : "checked_in"}`}>
      <td><Link href={`/patients/${r.patient_id}#results`}>{r.patient_name}</Link></td>
      <td><strong>{r.title}</strong><br /><span className="muted">{formatDate(r.taken_on)}{r.provider ? `, ${r.provider}` : ""}</span></td>
      <td><FindingPill f={r.finding} /></td>
      <td>{summary(r)}</td>
      <td style={{ whiteSpace: "nowrap" }}>
        {withReview && isDoctor && <button className="small" onClick={() => review(r.id)}>Mark reviewed</button>}
        {!withReview && (r.released_at ? <span className="pill s-approved">Shared</span>
          : r.reviewed_at ? <span className="pill">Reviewed</span> : <span className="pill s-pending">To review</span>)}
      </td>
    </tr>
  );

  if (me && !CLINICAL.includes(me.role) && me.role !== "system_admin") {
    return (<><StaffNav me={me} /><main><p className="alert">Results are for doctors and nurses.</p></main></>);
  }

  return (
    <>
      <StaffNav me={me} />
      <main>
        <div className="page-head">
          <div>
            <h1>Results</h1>
            <p className="muted">Blood and radiology results. Open one to see the patient&apos;s trends and share it with them.</p>
          </div>
        </div>
        {error && <p className="alert">{error}</p>}

        <section className="card">
          <h2>Add a result</h2>
          <p className="muted" style={{ marginTop: 0 }}>Find the patient, then use <strong>Add blood result</strong> or <strong>Add radiology report</strong> in their file.</p>
          <PatientPicker onPick={(p) => router.push(`/patients/${p.id}#results`)} />
        </section>

        <section className="card">
          <h2>To review {todo && todo.length > 0 && <span className="pill s-pending">{todo.length}</span>}</h2>
          {todo?.length === 0 && <p className="muted">Nothing waiting. Results a nurse captures appear here for a doctor.</p>}
          {!!todo?.length && <div className="table-wrap"><table><tbody>{todo.map((r) => row(r, true))}</tbody></table></div>}
        </section>

        <section className="card">
          <h2>Latest results</h2>
          {recent.length === 0 && <p className="muted">No results captured yet.</p>}
          {recent.length > 0 && <div className="table-wrap"><table><tbody>{recent.map((r) => row(r, false))}</tbody></table></div>}
        </section>
      </main>
    </>
  );
}
