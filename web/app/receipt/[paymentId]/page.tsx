"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ReceiptView } from "../../PrintedDocuments";
import { api, getToken } from "@/lib/api";
import type { ReceiptPaper } from "@/lib/afterVisit";

/** Proof of payment, for staff to print and for the account holder (from the patient website). */
export default function ReceiptPage() {
  const { paymentId } = useParams<{ paymentId: string }>();
  const [r, setR] = useState<ReceiptPaper | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const patient = new URLSearchParams(window.location.search).has("mine") ? sessionStorage.getItem("mediflow.patientToken") : null;
    if (!patient && !getToken()) { setError("Please sign in first, then open the receipt again."); return; }
    (patient ? api<ReceiptPaper>(`/portal/payments/${paymentId}/receipt`, {}, patient) : api<ReceiptPaper>(`/payments/${paymentId}/receipt`))
      .then(setR).catch((e) => setError(e.message));
  }, [paymentId]);

  if (error) return <main><p className="alert" role="alert">{error}</p></main>;
  if (!r) return <main><p className="muted">Loading…</p></main>;
  return (
    <main>
      <p className="no-print buttons" style={{ justifyContent: "center" }}><button onClick={() => window.print()}>Print</button>
        <button className="secondary" onClick={() => (window.history.length > 1 ? window.history.back() : window.close())}>Back</button></p>
      <ReceiptView r={r} />
    </main>
  );
}
