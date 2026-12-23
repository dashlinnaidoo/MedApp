"use client";

import { useEffect, useState } from "react";
import { Ask } from "./Conversations";
import { apiBlob, api, formatDate, formatDay, formatWhen, rands } from "@/lib/api";
import type { Bill, BookAgain, Checkout, VisitPaper } from "@/lib/afterVisit";
import type { MyConversationDetail } from "@/lib/messages";

/** Everything about one visit on one page: what was found, what to pay, the papers, and what is next. */
export default function VisitCheckout({ id, token, onBack, onBook, onRepeats, onAsked }: {
  id: string; token: string; onBack: () => void; onBook: (b: BookAgain) => void; onRepeats: () => void;
  onAsked: (c: MyConversationDetail) => void;
}) {
  const [v, setV] = useState<Checkout | null>(null);
  const [error, setError] = useState("");
  const [asking, setAsking] = useState(false);
  useEffect(() => {
    api<Checkout>(`/portal/visits/${encodeURIComponent(id)}/checkout`, {}, token).then(setV).catch((e) => setError(e.message));
  }, [id, token]);

  if (asking && v) return <Ask token={token} aboutId={v.patient_id} back="Back to this visit" onAsked={onAsked} onBack={() => setAsking(false)} />;
  return (
    <>
      <p style={{ marginTop: 0 }}><button className="small secondary" onClick={onBack}>Back to my visits</button></p>
      {error && <p className="alert" role="alert">{error}</p>}
      {!v && !error && <p className="muted">Loading…</p>}
      {v && (<>
        <h2 style={{ fontSize: "1.5rem", marginBottom: 0 }}>{v.kind === "repeat" ? "Repeat prescription" : "Visit"} on {formatDate(v.seen_on)}</h2>
        <p className="muted">{v.patient_name}, {v.kind === "repeat" ? "approved" : "seen"} by {v.doctor_name}</p>
        {v.updated_at && <p className="notice" role="status"><strong>Updated {formatWhen(v.updated_at)}.</strong> The doctor changed something after the visit. This page shows the latest.</p>}

        {v.summary && <section className="card"><h2>What the doctor said</h2><p style={{ whiteSpace: "pre-wrap", margin: 0 }}>{v.summary}</p></section>}

        {v.follow_up && (
          <section className="card">
            <h2>What is next</h2>
            <p>{v.follow_up.booked_for
              ? <>Your next visit is booked for <strong>{formatWhen(v.follow_up.booked_for)}</strong>.</>
              : v.follow_up.due ? <>The doctor would like to see you again around <strong>{formatDay(v.follow_up.due)}</strong>.</>
              : <>Follow-up: {v.follow_up.text}</>}</p>
            {v.follow_up.book && !v.follow_up.booked_for && <button onClick={() => onBook(v.follow_up!.book!)}>Book it</button>}
          </section>
        )}

        {v.kind === "visit" && <WhatToPay bill={v.bill} />}

        {v.medicines.length > 0 && (
          <section className="card">
            <h2>Your medicine</h2>
            {v.medicines.map((m, i) => (
              <div key={i} className="rx"><p style={{ margin: 0 }}>{m.line}</p>
                {m.instructions && <p className="muted" style={{ margin: 0 }}>{m.instructions}</p>}</div>
            ))}
            <button className="secondary" onClick={onRepeats}>Ask for a repeat</button>
          </section>
        )}

        {v.documents.length > 0 && <Papers papers={v.documents} visitId={v.id} token={token} />}

        <section className="card">
          <h2>Questions about this visit?</h2>
          <p>Write to the practice. In an emergency, call <a href="tel:112">112</a>.</p>
          <button className="secondary" onClick={() => setAsking(true)}>Ask the practice</button>
        </section>
      </>)}
    </>
  );
}

const NO_BILL: Record<string, string> = {
  being_prepared: "The practice is still preparing your invoice. We'll show it here when it is ready.",
  no_charge: "There is no charge for this visit.",
  cancelled: "The invoice for this visit was cancelled. You don't owe anything for it.",
  other_account: "The invoice goes to the person who pays this account.",
};

function WhatToPay({ bill: b }: { bill: Bill }) {
  if (b.state !== "ready") return <section className="card"><h2>What to pay</h2><p style={{ margin: 0 }}>{NO_BILL[b.state]}</p></section>;
  const lines: [string, number][] = [["To be sent to your medical aid", b.to_send_cents], ["With your medical aid", b.with_medical_aid_cents], ["Paid", b.paid_cents]];
  const aid = b.to_send_cents + b.with_medical_aid_cents > 0;
  return (
    <section className="card">
      <h2>What to pay</h2>
      <p style={{ fontSize: "1.4rem", margin: 0 }}><strong>{rands(b.owed_cents)}</strong></p>
      <p className="muted">{b.owed_cents > 0 ? "Still to pay. Pay at reception by card, cash or EFT." : "Nothing to pay now."}
        {aid && " If your medical aid doesn't pay all of its part, we'll let you know."}</p>
      <ul className="plain costs" style={{ listStyle: "none", padding: 0 }}>
        <li><span>Invoice {b.number}</span><span>{rands(b.total_cents)}</span></li>
        {lines.filter(([, n]) => n > 0).map(([k, n]) => <li key={k}><span>{k}</span><span>{rands(n)}</span></li>)}
      </ul>
    </section>
  );
}

function Papers({ papers, visitId, token }: { papers: VisitPaper[]; visitId: string; token: string }) {
  const [error, setError] = useState("");
  async function openScan(id: string) {
    setError("");
    try { window.open(URL.createObjectURL(await apiBlob(`/portal/documents/${id}/file`, token)), "_blank", "noopener"); }
    catch (e) { setError((e as Error).message); }
  }
  return (
    <section className="card">
      <h2>Documents</h2>
      <ul className="history">
        {papers.map((p) => (
          <li key={`${p.kind}${p.id}`}>{p.kind === "scan"
            ? <button className="link" onClick={() => openScan(p.id)}>{p.title}</button>
            : <a href={p.kind === "receipt" ? `/receipt/${p.id}?mine` : `/document?visit=${visitId}&kind=${p.kind}`}>{p.title}</a>}</li>
        ))}
      </ul>
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
