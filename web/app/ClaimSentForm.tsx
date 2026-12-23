"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CLINICAL, FRONT_DESK, api, rands, type Role } from "@/lib/api";
import { SENT_VIA, practiceDay, type ClaimDetail, type Problem } from "@/lib/claims";

const MANAGERS: Role[] = ["practice_manager", "system_admin"];

/** Where a problem is fixed, for people who may open that page, or who to ask. */
function Fix({ p, role }: { p: Problem; role: Role }) {
  if (!p.fix_link) return null;
  const [allowed, ask]: [Role[] | null, string] = p.fix_link.startsWith("/patients") ? [FRONT_DESK, "Ask reception to do this."]
    : p.fix_link.startsWith("/staff") ? [MANAGERS, "Ask the practice manager to do this."]
      : p.fix_link.startsWith("/consult") ? [CLINICAL, ""] : [null, ""];
  if (allowed && !allowed.includes(role)) return <>{ask}</>;
  return <Link href={p.fix_link}>Go to it</Link>;
}

/**
 * Staff send the claim to the scheme themselves, then say here how and when.
 * Used on the claims page and beside a visit at reception.
 */
export default function ClaimSentForm({ invoiceId, claim, role, onDone, onCancel }: {
  invoiceId: string; claim?: ClaimDetail; role: Role; onDone: () => void; onCancel?: () => void;
}) {
  const [c, setC] = useState<ClaimDetail | null>(claim ?? null);
  const [via, setVia] = useState("");
  const [reference, setReference] = useState("");
  const [sentOn, setSentOn] = useState(practiceDay());
  const [looked, setLooked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api<ClaimDetail>(`/invoices/${invoiceId}/claim`).then(setC).catch((e) => setError(e.message));
  }, [invoiceId]);
  useEffect(() => { if (claim) setC(claim); else load(); }, [claim, load]);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await api(`/claims/${c!.id}/sent`, { method: "POST", body: JSON.stringify({
        via: via || null, reference: reference || null, sent_on: sentOn || null, confirm_warnings: looked }) });
      onDone();
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  if (!c) return error ? <p className="alert" role="alert">{error}</p> : <p className="muted">Loading…</p>;
  const blocking = c.problems.filter((p) => p.blocking), warnings = c.problems.filter((p) => !p.blocking);
  const id = (x: string) => `${x}-${invoiceId}`;
  return (
    <form className="scan-box" style={{ textAlign: "left" }} onSubmit={save}>
      <h3 style={{ marginTop: 0 }}>{c.status === "rejected" ? "Send the corrected claim again" : `Claim ${rands(c.claimed_cents)} from ${c.scheme || "the medical aid"}`}</h3>
      {blocking.length > 0 && (
        <div className="alert" role="alert">
          <strong>Put this right before you send it:</strong>
          <ul className="plain">{blocking.map((p) => <li key={p.code}>{p.message} <Fix p={p} role={role} /></li>)}</ul>
        </div>
      )}
      {warnings.length > 0 && (
        <div className="notice">
          <strong>Look at this first:</strong>
          <ul className="plain">{warnings.map((p) => <li key={p.code}>{p.message} <Fix p={p} role={role} /></li>)}</ul>
        </div>
      )}
      {blocking.length === 0 && (<>
        <p>Send the claim to the scheme yourself, then fill this in. MediFlow doesn&apos;t send it for you.</p>
        <HowToClaim c={c} role={role} onSaved={load} />
        <div className="row" style={{ alignItems: "flex-end" }}>
          <div><label htmlFor={id("via")}>How did you send it?</label>
            <select id={id("via")} required value={via} onChange={(e) => setVia(e.target.value)}>
              <option value="">Choose…</option>
              {SENT_VIA.map(([k, text]) => <option key={k} value={k}>{text}</option>)}
            </select></div>
          <div><label htmlFor={id("ref")}>Scheme&apos;s reference (optional)</label>
            <input id={id("ref")} maxLength={100} value={reference} onChange={(e) => setReference(e.target.value)} /></div>
          <div><label htmlFor={id("on")}>Date sent</label>
            <input id={id("on")} type="date" required min={c.service_date} max={practiceDay()} value={sentOn} onChange={(e) => setSentOn(e.target.value)} /></div>
        </div>
        {warnings.length > 0 && (
          <label style={{ fontWeight: 400 }}><input type="checkbox" className="tick" checked={looked} required
            onChange={(e) => setLooked(e.target.checked)} />I looked at this, and the claim is right</label>
        )}
      </>)}
      {error && <p className="alert" role="alert" style={{ marginTop: "0.75rem" }}>{error}</p>}
      <div className="buttons" style={{ marginTop: "0.9rem" }}>
        {blocking.length === 0 ? <button type="submit" className="small" disabled={busy}>Mark claim as sent</button>
          : <button type="button" className="small secondary" onClick={() => { if (claim) onDone(); else load(); }}>Check again</button>}
        {onCancel && <button type="button" className="small secondary" onClick={onCancel}>Cancel</button>}
      </div>
    </form>
  );
}

/** The practice's own notes on claiming from this scheme. Billing and the manager keep them up to date. */
function HowToClaim({ c, role, onSaved }: { c: ClaimDetail; role: Role; onSaved: () => void }) {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState("");
  const mayEdit = ["billing_admin", "practice_manager", "system_admin"].includes(role) && !!c.scheme;
  async function save() {
    try {
      await api("/scheme-rules/claiming", { method: "PUT", body: JSON.stringify({ scheme: c.scheme, how_to_claim: text }) });
      setText(null); onSaved();
    } catch (e) { setError((e as Error).message); }
  }
  if (text !== null) return (
    <div>
      <label htmlFor={`how-${c.id}`}>How to claim from {c.scheme}</label>
      <textarea id={`how-${c.id}`} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
      {error && <p className="error" role="alert">{error}</p>}
      <div className="buttons" style={{ margin: "0.5rem 0" }}>
        <button type="button" className="small" onClick={save}>Save</button>
        <button type="button" className="small secondary" onClick={() => setText(null)}>Cancel</button>
      </div>
    </div>
  );
  if (!c.how_to_claim && !mayEdit) return null;
  return (
    <div className="notice">
      <strong>How to claim from {c.scheme}</strong>
      <div style={{ whiteSpace: "pre-wrap" }}>{c.how_to_claim || "Nothing written down yet."}</div>
      {mayEdit && <button type="button" className="link" onClick={() => setText(c.how_to_claim)}>{c.how_to_claim ? "Change this" : "Add how you do it"}</button>}
    </div>
  );
}
