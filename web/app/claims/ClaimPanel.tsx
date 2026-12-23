"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import BenefitChecks, { benefitWords } from "../BenefitChecks";
import ClaimSentForm from "../ClaimSentForm";
import { CASHIER, FRONT_DESK, api, formatDay, formatWhen, rands, type Me, type Person } from "@/lib/api";
import { CLAIM_WORDS, SENT_VIA, cents, practiceDay, type Claim, type ClaimDetail, type Rejection } from "@/lib/claims";

const EVENT_WORDS: Record<string, string> = {
  imported: "Added from the invoice", sent: "Marked as sent", pending: "The scheme is busy with it", accepted: "Accepted", rejected: "Rejected",
  part_paid: "Paid short", paid: "Paid", disputed: "Asked the scheme again", patient_owes: "Rest billed to the patient", write_off: "Rest written off",
  closed: "Closed", reopened: "Opened again", owner: "Given to", follow_up: "Follow-up date changed", codes_corrected: "Diagnosis code updated",
};
const WAITING = ["submitted", "pending", "accepted"];

/** Everything about one claim: what to do next, what was sent and what happened so far. */
export default function ClaimPanel({ id, version, me, heading, onChanged, onPay, onClose }: {
  id: string; version: number; me: Me; heading?: boolean; onChanged: () => void; onPay: (c: Claim) => void; onClose?: () => void;
}) {
  const [c, setC] = useState<ClaimDetail | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [benefits, setBenefits] = useState(false);
  const [error, setError] = useState("");
  const isBilling = ["billing_admin", "practice_manager", "system_admin"].includes(me.role);

  const load = useCallback(() => {
    api<ClaimDetail>(`/claims/${id}`).then((x) => { setC(x); setError(""); }).catch((e) => setError(e.message));
  }, [id]);
  useEffect(() => { load(); }, [load, version]);
  useEffect(() => { if (isBilling) api<Person[]>("/tasks/people").then(setPeople).catch(() => {}); }, [isBilling]);

  async function plan(body: object) {
    try { setC(await api<ClaimDetail>(`/claims/${id}`, { method: "PATCH", body: JSON.stringify(body) })); setError(""); onChanged(); }
    catch (e) { setError((e as Error).message); }
  }

  if (!c) return error ? <p className="alert" role="alert">{error}</p> : <p className="muted">Loading…</p>;
  const unsent = ["ready", "needs_correction"].includes(c.status) || (c.status === "closed" && c.attempt === 0 && c.invoice_status !== "void");
  const via = SENT_VIA.find(([k]) => k === c.submitted_via)?.[1];
  return (
    <div>
      {heading && (
        <div className="task-head">
          <h2>{c.patient_name} <span className={`pill s-${c.status}`}>{CLAIM_WORDS[c.status]}</span></h2>
          <button className="small secondary" onClick={onClose}>Close</button>
        </div>
      )}
      {error && <p className="alert" role="alert">{error}</p>}
      <div className="task-body">
        <div>
          <h3>Next step</h3>
          <p style={{ marginTop: 0 }}>{c.next_step}</p>
          {c.status === "rejected" && <p><strong>{c.rejection_label}</strong>{c.rejection_reason && `: ${c.rejection_reason}`}</p>}
          {["member_details", "dependant_code"].includes(c.rejection_category ?? "") && !FRONT_DESK.includes(me.role)
            && <p className="muted">Ask reception to change the patient&apos;s details.</p>}
          {(unsent || c.status === "rejected") && <ClaimSentForm invoiceId={c.invoice_id} claim={c} role={me.role} onDone={onChanged} />}
          {isBilling && WAITING.includes(c.status) && <Answer c={c} onDone={onChanged} />}
          {isBilling && ["part_paid", "rejected"].includes(c.status) && <Settle key={c.status} c={c} onDone={onChanged} />}
          {isBilling && [...WAITING, "part_paid"].includes(c.status) && (
            <p><button className="small secondary" onClick={() => { onPay(c); window.scrollTo({ top: 0 }); }}>Enter a payment for this claim</button></p>
          )}
          {!isBilling && !unsent && !["rejected", "paid", "closed"].includes(c.status) && <p className="muted">Billing records the scheme&apos;s answer and payment.</p>}
        </div>
        <div>
          <h3>The claim</h3>
          <dl className="doc-meta">
            <dt>Patient</dt><dd>{FRONT_DESK.includes(me.role) ? <Link href={`/patients/${c.patient_id}`}>{c.patient_name}</Link> : c.patient_name}</dd>
            <dt>Scheme</dt><dd>{c.scheme || "Not on file"}, member {c.member_number || "number missing"}{c.dependant_code && `, dependant ${c.dependant_code}`}</dd>
            <dt>Visit</dt><dd>{formatDay(c.service_date)}{c.doctor_name && `, ${c.doctor_name}`}</dd>
            <dt>Diagnosis</dt><dd>{c.icd10_codes.join(", ") || "No code"}</dd>
            <dt>Items</dt><dd>{c.lines.map((l, i) => <div key={i}>{l.code} {l.description}{l.quantity > 1 && ` × ${l.quantity}`}, {rands(l.quantity * l.unit_cents)}</div>)}
              {c.lines.length === 0 && "None yet"}</dd>
            <dt>Claimed</dt><dd>{rands(c.claimed_cents)}{c.claimed_cents < c.invoice_total_cents && ` of the ${rands(c.invoice_total_cents)} invoice`}</dd>
            {c.approved_cents != null && <><dt>Approved</dt><dd>{rands(c.approved_cents)}</dd></>}
            {c.scheme_paid_cents > 0 && <><dt>Paid by scheme</dt><dd>{rands(c.scheme_paid_cents)}{c.outstanding_cents > 0 && `, ${rands(c.outstanding_cents)} short`}</dd></>}
            {c.attempt > 0 && c.submitted_at && <><dt>Sent</dt><dd>{formatWhen(c.submitted_at).split(" at ")[0]}{via && `. ${via}`}{c.scheme_reference && `. Reference ${c.scheme_reference}`}</dd></>}
            {(unsent || c.status === "rejected") && <><dt>Send before</dt><dd>{formatDay(c.claim_deadline)}</dd></>}
            <dt>Benefits</dt><dd>{c.benefit_check ? benefitWords(c.benefit_check) : "Not checked"}{" "}
              <button type="button" className="link" onClick={() => setBenefits(!benefits)}>{benefits ? "Hide" : "See or check"}</button></dd>
          </dl>
          {benefits && <BenefitChecks patientId={c.patient_id} onSaved={onChanged} />}
          {isBilling && !["paid", "closed"].includes(c.status) && (
            <div className="row" style={{ alignItems: "flex-end" }}>
              <div><label htmlFor={`owner-${id}`}>Who looks after it</label>
                <select id={`owner-${id}`} value={c.owner_id ?? ""} onChange={(e) => plan({ owner_id: e.target.value || null })}>
                  <option value="">Anyone in billing</option>
                  {people.filter((p) => CASHIER.includes(p.role) && p.role !== "system_admin").map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
                </select></div>
              {WAITING.includes(c.status) && (
                <div><label htmlFor={`follow-${id}`}>Ask the scheme again on</label>
                  <input id={`follow-${id}`} type="date" min={practiceDay()} value={c.follow_up_on ?? ""}
                    onChange={(e) => e.target.value >= practiceDay() && plan({ follow_up_on: e.target.value })} /></div>
              )}
            </div>
          )}
          <h3 style={{ marginTop: "1.25rem" }}>History</h3>
          {c.events.length === 0 && <p className="muted">Nothing yet.</p>}
          <ul className="history">
            {[...c.events].reverse().map((e, i) => (
              <li key={i}><strong>{EVENT_WORDS[e.event] ?? e.event}</strong>{e.amount_cents != null && `, ${rands(e.amount_cents)}`}
                {e.note && `. ${e.note}`}{e.reference && `. Reference ${e.reference}`}
                <div className="muted">{e.actor_name}, {formatWhen(e.at)}</div></li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}

function Answer({ c, onDone }: { c: ClaimDetail; onDone: () => void }) {
  const choices = ([["accepted", "It accepted the claim"], ["rejected", "It rejected the claim"], ["pending", "It is still busy with it"]] as const)
    .filter(([k]) => c.status === "submitted" || k === "rejected" || (k === "accepted" && c.status === "pending"));
  const [status, setStatus] = useState("");
  const [form, setForm] = useState({ reference: "", approved: "", category: "", reason: "", note: "" });
  const [reasons, setReasons] = useState<Rejection[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { api<{ rejections: Rejection[] }>("/claims/options").then((o) => setReasons(o.rejections)).catch(() => {}); }, []);
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const id = (k: string) => `${k}-${c.id}`;

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await api(`/claims/${c.id}/response`, { method: "POST", body: JSON.stringify({ status, reference: form.reference || null, note: form.note || null,
        approved_cents: status === "accepted" ? cents(form.approved) : null, category: status === "rejected" ? form.category : null,
        reason: status === "rejected" ? form.reason || null : null }) });
      setStatus(""); setForm({ reference: "", approved: "", category: "", reason: "", note: "" });
      onDone();
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <form className="scan-box" onSubmit={save}>
      <label htmlFor={id("answer")} style={{ marginTop: 0 }}>What did the scheme say?</label>
      <select id={id("answer")} required value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">Choose…</option>{choices.map(([k, text]) => <option key={k} value={k}>{text}</option>)}
      </select>
      {status === "accepted" && (<><label htmlFor={id("approved")}>Amount it approved (R, optional)</label>
        <input id={id("approved")} type="number" inputMode="decimal" min="0.01" step="0.01" value={form.approved} onChange={set("approved")} /></>)}
      {status === "rejected" && (<>
        <label htmlFor={id("category")}>Why?</label>
        <select id={id("category")} required value={form.category} onChange={set("category")}>
          <option value="">Choose…</option>{reasons.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
        </select>
        {form.category && <p className="muted" style={{ margin: "0.4rem 0 0" }}>{reasons.find((r) => r.value === form.category)?.advice}</p>}
        <label htmlFor={id("reason")}>The scheme&apos;s own words{form.category === "other" ? "" : " (optional)"}</label>
        <input id={id("reason")} maxLength={300} required={form.category === "other"} value={form.reason} onChange={set("reason")} />
      </>)}
      {status && (<>
        <label htmlFor={id("reference")}>Scheme&apos;s reference (optional)</label>
        <input id={id("reference")} maxLength={100} value={form.reference} onChange={set("reference")} />
        <label htmlFor={id("note")}>Note (optional)</label>
        <input id={id("note")} maxLength={1000} value={form.note} onChange={set("note")} />
      </>)}
      {error && <p className="alert" role="alert" style={{ marginTop: "0.75rem" }}>{error}</p>}
      <div style={{ marginTop: "0.75rem" }}><button type="submit" className="small" disabled={busy || !status}>Save the answer</button></div>
    </form>
  );
}

type Outcome = "dispute" | "patient_owes" | "write_off";

/** What happens to the part the scheme didn't pay. The patient owes nothing until staff say so here. */
function Settle({ c, onDone }: { c: ClaimDetail; onDone: () => void }) {
  const [choice, setChoice] = useState<Outcome | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const left = rands(c.outstanding_cents);
  const TEXT: Record<Outcome, [string, string, string]> = {
    dispute: ["Ask the scheme again", "The claim goes back to waiting for the scheme. The patient still owes nothing for this part.", "What did you ask the scheme to correct?"],
    patient_owes: ["Bill the patient", `${left} moves to the patient's account, and this claim closes.`, "Note (optional)"],
    write_off: ["Write it off", `Nobody pays the ${left}, and this claim closes.`, "Why? (optional)"],
  };
  const options: Outcome[] = c.status === "part_paid" ? ["dispute", "patient_owes", "write_off"] : ["patient_owes", "write_off"];

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try { await api(`/claims/${c.id}/settle`, { method: "POST", body: JSON.stringify({ outcome: choice, note: note || null }) }); onDone(); }
    catch (err) { setError((err as Error).message); setBusy(false); }
  }

  return (
    <div className="scan-box">
      <strong>{c.status === "part_paid" ? `The scheme paid ${left} too little.` : "Or stop claiming."}</strong>
      {!choice ? (
        <div className="buttons" style={{ marginTop: "0.6rem" }}>
          {options.map((o) => <button key={o} className="small secondary" onClick={() => setChoice(o)}>{TEXT[o][0]}</button>)}
        </div>
      ) : (
        <form onSubmit={save}>
          <p>{TEXT[choice][1]}</p>
          <label htmlFor={`settle-${c.id}`}>{TEXT[choice][2]}</label>
          <input id={`settle-${c.id}`} maxLength={1000} required={choice === "dispute"} value={note} onChange={(e) => setNote(e.target.value)} />
          {error && <p className="alert" role="alert" style={{ marginTop: "0.75rem" }}>{error}</p>}
          <div className="buttons" style={{ marginTop: "0.75rem" }}>
            <button type="submit" className="small" disabled={busy}>{TEXT[choice][0]}</button>
            <button type="button" className="small secondary" onClick={() => { setChoice(null); setError(""); }}>Go back</button>
          </div>
        </form>
      )}
    </div>
  );
}
