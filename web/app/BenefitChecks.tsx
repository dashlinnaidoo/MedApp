"use client";

import { useCallback, useEffect, useState } from "react";
import { api, formatDate, formatDay, rands } from "@/lib/api";
import { MEMBERSHIP, cents, practiceDay, type BenefitCheck } from "@/lib/claims";

/** One line on what the scheme said, e.g. "Active. Covers R 400,00, patient pays R 50,00 extra." */
export function benefitWords(b: BenefitCheck) {
  const member = b.membership_status === "unknown" ? "Membership not confirmed" : `Membership ${b.membership_status}`;
  const money = [b.covers_cents != null && `covers up to ${rands(b.covers_cents)}`,
    !!b.copay_cents && `co-payment ${rands(b.copay_cents)}`].filter(Boolean).join(", ");
  return `${member}${money ? `, ${money}` : ""}.`;
}

const EMPTY = { membership_status: "", valid_until: "", covers: "", copay: "", benefits: "", authorisation_number: "",
  checked_via: "Phone", reference: "" };

/**
 * Staff phone the scheme or look on its website, and write down what it said.
 * Until then nobody knows what the patient will pay, and the screens say so.
 */
export default function BenefitChecks({ patientId, onSaved }: { patientId: string; onSaved?: () => void }) {
  const [rows, setRows] = useState<BenefitCheck[] | null>(null);
  const [form, setForm] = useState<typeof EMPTY | null>(null);
  const [needsAuth, setNeedsAuth] = useState(false);
  const [card, setCard] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    api<BenefitCheck[]>(`/patients/${patientId}/benefit-checks`).then(setRows).catch((e) => setError(e.message));
  }, [patientId]);
  useEffect(() => { load(); }, [load]);
  const id = (k: string) => `benefit-${k}-${patientId}`;
  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setForm((f) => f && { ...f, [k]: e.target.value });

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!form) return;
    setBusy(true); setError("");
    try {
      await api(`/patients/${patientId}/benefit-checks`, { method: "POST", body: JSON.stringify({
        membership_status: form.membership_status, valid_until: form.valid_until || null, benefits: form.benefits,
        covers_cents: cents(form.covers), copay_cents: cents(form.copay), authorisation_required: needsAuth,
        authorisation_number: (needsAuth && form.authorisation_number) || null, checked_via: form.checked_via,
        reference: form.reference || null, card_matches: card }) });
      setForm(null); setNeedsAuth(false); setCard(false);
      load(); onSaved?.();
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  const last = rows?.[0];
  const expired = last?.valid_until && last.valid_until < practiceDay();
  return (
    <div id="benefits">
      <h3>Benefits</h3>
      {rows?.length === 0 && !form && <p className="muted">Not checked yet, so what the patient pays isn&apos;t known.</p>}
      {last && !form && (
        <p style={{ margin: "0 0 0.5rem" }}><strong>{benefitWords(last)}</strong>{expired && <> <span className="pill s-overdue">Out of date</span></>}
          {last.authorisation_required && <><br />Authorisation: {last.authorisation_number ?? "needed, no number yet"}</>}
          {last.benefits && <><br />{last.benefits}</>}
          <br /><span className="muted">Checked by {last.checked_by_name} on {formatDate(last.checked_at)}
            {last.checked_via && ` (${last.checked_via.toLowerCase()})`}{last.reference && `, reference ${last.reference}`}
            {last.valid_until && `. Valid until ${formatDay(last.valid_until)}`}</span></p>
      )}
      {!form && rows && <button type="button" className="small secondary" onClick={() => setForm(EMPTY)}>{last ? "Check benefits again" : "Record a benefit check"}</button>}
      {error && <p className="alert" role="alert" style={{ marginTop: "0.5rem" }}>{error}</p>}
      {form && (
        <form className="scan-box" onSubmit={save}>
          <p style={{ marginTop: 0 }}>Ask the scheme by phone or on its website, then write down what it said. Leave out what it didn&apos;t say.</p>
          <div className="row" style={{ alignItems: "flex-end" }}>
            <div><label htmlFor={id("status")}>Membership</label>
              <select id={id("status")} required value={form.membership_status} onChange={set("membership_status")}>
                <option value="">Choose…</option>{MEMBERSHIP.map(([k, text]) => <option key={k} value={k}>{text}</option>)}
              </select></div>
            <div><label htmlFor={id("covers")}>Covers for this visit (R)</label>
              <input id={id("covers")} type="number" inputMode="decimal" min="0" step="0.01" value={form.covers} onChange={set("covers")} /></div>
            <div><label htmlFor={id("copay")}>Co-payment (R)</label>
              <input id={id("copay")} type="number" inputMode="decimal" min="0" step="0.01" value={form.copay} onChange={set("copay")} /></div>
            <div><label htmlFor={id("until")}>Valid until</label>
              <input id={id("until")} type="date" value={form.valid_until} onChange={set("valid_until")} /></div>
          </div>
          <label htmlFor={id("benefits")}>Benefits left (optional)</label>
          <input id={id("benefits")} maxLength={2000} placeholder="e.g. 3 GP visits left this year" value={form.benefits} onChange={set("benefits")} />
          <label style={{ fontWeight: 400 }}><input type="checkbox" className="tick" checked={needsAuth} onChange={(e) => setNeedsAuth(e.target.checked)} />
            The scheme wants an authorisation number</label>
          {needsAuth && (<><label htmlFor={id("auth")}>Authorisation number (add it later if you don&apos;t have it)</label>
            <input id={id("auth")} maxLength={60} value={form.authorisation_number} onChange={set("authorisation_number")} /></>)}
          <div className="row" style={{ alignItems: "flex-end" }}>
            <div><label htmlFor={id("via")}>How did you check?</label>
              <select id={id("via")} value={form.checked_via} onChange={set("checked_via")}>
                {["Phone", "Scheme's website", "Email", "Other"].map((x) => <option key={x}>{x}</option>)}
              </select></div>
            <div><label htmlFor={id("ref")}>Their reference or who you spoke to (optional)</label>
              <input id={id("ref")} maxLength={100} value={form.reference} onChange={set("reference")} /></div>
          </div>
          <label style={{ fontWeight: 400 }}><input type="checkbox" className="tick" checked={card} onChange={(e) => setCard(e.target.checked)} />
            I compared this with the patient&apos;s card</label>
          <div className="buttons" style={{ marginTop: "0.9rem" }}>
            <button type="submit" className="small" disabled={busy}>Save benefit check</button>
            <button type="button" className="small secondary" onClick={() => setForm(null)}>Cancel</button>
          </div>
        </form>
      )}
      {(rows?.length ?? 0) > 1 && !form && (
        <details style={{ marginTop: "0.5rem" }}><summary>Earlier checks</summary>
          <ul className="history">{rows!.slice(1).map((b) => <li key={b.id}>{benefitWords(b)}
            <div className="muted">{b.checked_by_name}, {formatDate(b.checked_at)}</div></li>)}</ul></details>
      )}
    </div>
  );
}
