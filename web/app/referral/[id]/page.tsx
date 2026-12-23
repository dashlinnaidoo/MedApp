"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, formatDate, type Patient, type Practice } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";
import type { Referral } from "@/lib/visitFlow";

/** A referral letter on the practice's letterhead, signed by hand after printing. */
export default function ReferralLetter() {
  const { id } = useParams<{ id: string }>();
  const me = useStaff();
  const [r, setR] = useState<Referral | null>(null);
  const [p, setP] = useState<Patient | null>(null);
  const [practice, setPractice] = useState<Practice | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!me) return;
    Promise.all([api<Referral>(`/referrals/${id}`), api<Practice>("/practice")])
      .then(async ([x, pr]) => { setP(await api<Patient>(`/patients/${x.patient_id}`)); setR(x); setPractice(pr); })
      .catch((e) => setError(e.message));
  }, [id, me]);
  if (error) return <main><p className="alert">{error}</p></main>;
  if (!r || !p || !practice) return <main>Loading…</main>;
  const missing = [!practice.address && "practice address", !practice.bhf_practice_number && "practice number",
    !r.practitioner_hpcsa_number && "doctor's HPCSA number", !r.practitioner_qualification && "doctor's qualification"].filter(Boolean);
  return (
    <>
      <div className="no-print" style={{ maxWidth: 720, margin: "1rem auto" }}>
        <button onClick={() => window.print()} disabled={r.status === "draft"}>Print</button>
        {r.status === "draft" && <p className="alert">This letter is still a draft. Issue it in the visit before you print it.</p>}
        {missing.length > 0 && <p className="notice">Still needed on this letter: {missing.join(", ")}. The practice manager adds these under Practice and staff.</p>}
      </div>
      <article className="printable">
        <div style={{ borderBottom: "2px solid var(--primary)", marginBottom: "1.5rem", paddingBottom: "0.5rem" }}>
          <h2 style={{ margin: 0 }}>{practice.name}</h2>
          <p style={{ margin: "0.25rem 0 0" }}>{practice.address}</p>
          <p className="muted" style={{ margin: 0 }}>{[practice.phone && `Tel ${practice.phone}`, practice.email,
            practice.bhf_practice_number && `Practice no. ${practice.bhf_practice_number}`].filter(Boolean).join(" · ")}</p>
        </div>
        <p>{formatDate(r.issued_at ?? r.created_at)}</p>
        <p>{r.to_name}{r.to_speciality && <><br />{r.to_speciality}</>}</p>
        <p><strong>Referral: {p.first_name} {p.last_name}, born {formatDate(p.date_of_birth)}</strong></p>
        <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{r.letter}</p>
        <div style={{ marginTop: "3rem", breakInside: "avoid" }}>
          <p style={{ margin: 0 }}>______________________________</p>
          <p style={{ margin: "0.25rem 0 0" }}><strong>{r.practitioner_name}</strong><br />
            {r.practitioner_qualification && <>{r.practitioner_qualification}<br /></>}
            HPCSA reg. no. {r.practitioner_hpcsa_number ?? <span className="missing">not captured</span>}</p>
        </div>
      </article>
    </>
  );
}
