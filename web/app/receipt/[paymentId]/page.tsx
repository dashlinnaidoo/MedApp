"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, formatDate, formatDay, getToken, label, rands } from "@/lib/api";

type Receipt = {
  number: string; invoice_number: string; invoice_total_cents: number; patient_name: string; account_holder_name: string; service_date: string;
  amount_cents: number; method: string; reference: string | null; received_at: string; received_by_name: string;
  practice: { name: string; bhf_practice_number: string | null; address: string | null; phone: string | null; email: string | null; vat_number: string | null };
};

/** Proof of payment, for staff to print and for the account holder (from the patient website). */
export default function ReceiptPage() {
  const { paymentId } = useParams<{ paymentId: string }>();
  const [r, setR] = useState<Receipt | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const patient = new URLSearchParams(window.location.search).has("mine") ? sessionStorage.getItem("mediflow.patientToken") : null;
    if (!patient && !getToken()) { setError("Please sign in first, then open the receipt again."); return; }
    (patient ? api<Receipt>(`/portal/payments/${paymentId}/receipt`, {}, patient) : api<Receipt>(`/payments/${paymentId}/receipt`))
      .then(setR).catch((e) => setError(e.message));
  }, [paymentId]);

  if (error) return <main><p className="alert" role="alert">{error}</p></main>;
  if (!r) return <main><p className="muted">Loading…</p></main>;
  const credit = r.method === "credit_note";
  return (
    <main>
      <p className="no-print buttons" style={{ justifyContent: "center" }}><button onClick={() => window.print()}>Print</button>
        <button className="secondary" onClick={() => (window.history.length > 1 ? window.history.back() : window.close())}>Back</button></p>
      <article className="printable">
        <div style={{ borderBottom: "2px solid var(--primary)", marginBottom: "1.5rem", paddingBottom: "0.5rem" }}>
          <h2 style={{ margin: 0 }}>{r.practice.name}</h2>
          {r.practice.address && <p style={{ margin: "0.25rem 0 0" }}>{r.practice.address}</p>}
          <p className="muted" style={{ margin: 0 }}>{[r.practice.phone && `Tel ${r.practice.phone}`, r.practice.email].filter(Boolean).join(" · ")}
            {r.practice.bhf_practice_number && <><br />Practice no. {r.practice.bhf_practice_number}</>}
            {r.practice.vat_number && <><br />VAT no. {r.practice.vat_number}</>}</p>
        </div>
        <h1>{credit ? "Credit note" : "Receipt"}</h1>
        <dl className="doc-meta">
          <dt>Number</dt><dd>{r.number}</dd>
          <dt>Date</dt><dd>{formatDate(r.received_at)}</dd>
          <dt>Patient</dt><dd>{r.patient_name}</dd>
          {r.account_holder_name !== r.patient_name && <><dt>Account of</dt><dd>{r.account_holder_name}</dd></>}
          <dt>Invoice</dt><dd>{r.invoice_number} for the visit on {formatDay(r.service_date)}, {rands(r.invoice_total_cents)}</dd>
          <dt>{credit ? "Reason" : "Paid by"}</dt><dd>{credit ? r.reference : `${label(r.method)}${r.reference ? `, reference ${r.reference}` : ""}`}</dd>
          {r.received_by_name && <><dt>{credit ? "Recorded by" : "Received by"}</dt><dd>{r.received_by_name}</dd></>}
        </dl>
        <p style={{ fontSize: "1.5rem", borderTop: "1px solid var(--line)", paddingTop: "1rem" }}>{credit ? "Amount credited" : "Amount received"}: <strong>{rands(r.amount_cents)}</strong></p>
      </article>
    </main>
  );
}
