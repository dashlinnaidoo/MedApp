"use client";

import { useEffect, useMemo, useState } from "react";
import { api, formatDate, rands } from "@/lib/api";
import { cents, practiceDay, type Claim } from "@/lib/claims";

const PAYABLE = ["submitted", "pending", "accepted", "part_paid"];

/** One payment from a scheme, shared out over the claims on its statement. */
export default function SchemePayment({ first, onClose }: { first: Claim | null; onClose: (saved: boolean) => void }) {
  const [claims, setClaims] = useState<Claim[] | null>(null);
  const [scheme, setScheme] = useState(first?.scheme ?? "");
  const [reference, setReference] = useState("");
  const [paidOn, setPaidOn] = useState(practiceDay());
  // Rand amounts as typed, for the claims that are ticked.
  const [paid, setPaid] = useState<Record<string, string>>(first ? { [first.id]: (first.outstanding_cents / 100).toFixed(2) } : {});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Claim[]>("/claims").then((all) => setClaims(all.filter((c) => PAYABLE.includes(c.status)))).catch((e) => setError(e.message));
  }, []);
  const schemes = useMemo(() => [...new Set((claims ?? []).map((c) => c.scheme))].sort(), [claims]);
  const rows = (claims ?? []).filter((c) => c.scheme === scheme);
  const chosen = rows.filter((c) => c.id in paid);
  const total = chosen.reduce((sum, c) => sum + (cents(paid[c.id]) ?? 0), 0);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await api("/claims/remittance", { method: "POST", body: JSON.stringify({ scheme, reference, paid_on: paidOn,
        items: chosen.map((c) => ({ claim_id: c.id, paid_cents: cents(paid[c.id]) ?? 0 })) }) });
      onClose(true);
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  return (
    <form className="card" onSubmit={save}>
      <h2>Enter scheme payment</h2>
      <p className="muted">Copy the amounts from the scheme&apos;s statement. If one is wrong, nothing is saved.</p>
      {claims?.length === 0 ? <p>No claims are waiting for a payment. Mark them as sent first.</p> : (<>
        <div className="row" style={{ alignItems: "flex-end" }}>
          <div><label htmlFor="pay-scheme">Scheme</label>
            <select id="pay-scheme" required value={scheme} onChange={(e) => { setScheme(e.target.value); setPaid({}); }}>
              <option value="">Choose…</option>{schemes.map((s) => <option key={s}>{s}</option>)}
            </select></div>
          <div><label htmlFor="pay-ref">Payment reference</label>
            <input id="pay-ref" required maxLength={100} value={reference} onChange={(e) => setReference(e.target.value)} /></div>
          <div><label htmlFor="pay-on">Date paid</label>
            <input id="pay-on" type="date" required max={practiceDay()} value={paidOn} onChange={(e) => setPaidOn(e.target.value)} /></div>
        </div>
        {scheme && claims && (
          <fieldset className="pick">
            <legend>Which claims does it pay?</legend>
            {rows.map((c) => (
              <div key={c.id} className="pick-row">
                <label><input type="checkbox" className="tick" checked={c.id in paid} onChange={(e) => setPaid((p) => {
                  const { [c.id]: _, ...rest } = p;
                  return e.target.checked ? { ...rest, [c.id]: (c.outstanding_cents / 100).toFixed(2) } : rest;
                })} />{c.patient_name} <span className="muted">{c.invoice_number}, seen {formatDate(c.service_date)}. Still open {rands(c.outstanding_cents)}</span></label>
                {c.id in paid && <input type="number" inputMode="decimal" min="0" step="0.01" required aria-label={`Amount paid for ${c.patient_name}, ${c.invoice_number}`}
                  value={paid[c.id]} onChange={(e) => setPaid({ ...paid, [c.id]: e.target.value })} />}
              </div>
            ))}
          </fieldset>
        )}
      </>)}
      {error && <p className="alert" role="alert">{error}</p>}
      <div className="buttons" style={{ marginTop: "1rem" }}>
        <button type="submit" disabled={busy || chosen.length === 0}>Save payment of {rands(total)}</button>
        <button type="button" className="secondary" onClick={() => onClose(false)}>Cancel</button>
      </div>
    </form>
  );
}
