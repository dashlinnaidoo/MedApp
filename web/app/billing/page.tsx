"use client";

import Pill from "../Pill";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import InvoiceItems from "../InvoiceItems";
import StaffNav from "../StaffNav";
import { api, formatDate, label, rands, type Invoice } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

type Tab = "drafts" | "outstanding" | "all" | "reports";
type CashUp = { date: string; by_method: Record<string, number>; total_cents: number; payments: number;
  invoices_approved: number; billed_cents: number };
type Aged = { current: number; days_30: number; days_60: number; days_90_plus: number; total: number };

export default function Billing() {
  const me = useStaff();
  const [tab, setTab] = useState<Tab>("outstanding");
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [cash, setCash] = useState<CashUp | null>(null);
  const [aged, setAged] = useState<Aged | null>(null);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const isBilling = me?.role === "billing_admin" || me?.role === "practice_manager";

  const load = useCallback(async () => {
    setError("");
    try {
      if (tab === "reports") {
        setCash(await api<CashUp>("/reports/cash-up"));
        if (isBilling) setAged(await api<Aged>("/reports/aged-debt"));
      } else {
        const q = tab === "drafts" ? "?status=draft" : tab === "outstanding" ? "?outstanding=true" : "";
        setInvoices(await api<Invoice[]>(`/invoices${q}`));
      }
    } catch (e) { setError((e as Error).message); }
  }, [tab, isBilling]);

  useEffect(() => { if (me) load(); }, [me, load]);

  async function act(path: string, body?: unknown) {
    setError("");
    try {
      await api(path, { method: "POST", body: body ? JSON.stringify(body) : undefined });
      load();
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <>
      <StaffNav me={me} />
      <main>
        <h1>Billing</h1>
        <div className="tabs">
          {(["drafts", "outstanding", "all", "reports"] as Tab[]).map((t) => (
            <button key={t} className={tab === t ? "" : "secondary"} onClick={() => setTab(t)}>
              {t === "drafts" ? "To approve" : t === "reports" ? "Cash-up & reports" : t[0].toUpperCase() + t.slice(1)}
            </button>
          ))}
        </div>
        {error && <p className="alert">{error}</p>}

        {tab === "reports" && cash && (
          <div className="grid">
            <div className="card"><div className="stat">{rands(cash.total_cents)}</div>Received today ({cash.payments} payments)
              {Object.entries(cash.by_method).map(([m, v]) => <div key={m} className="muted">{label(m)}: {rands(v)}</div>)}
            </div>
            <div className="card"><div className="stat">{rands(cash.billed_cents)}</div>Billed today ({cash.invoices_approved} invoices)</div>
            {aged && (
              <div className="card"><div className="stat">{rands(aged.total)}</div>Outstanding
                <div className="muted">Under 30 days: {rands(aged.current)}</div>
                <div className="muted">30–59 days: {rands(aged.days_30)}</div>
                <div className="muted">60–89 days: {rands(aged.days_60)}</div>
                <div className="muted">90+ days: {rands(aged.days_90_plus)}</div>
              </div>
            )}
          </div>
        )}

        {tab !== "reports" && (
          <section className="card">
            <input type="search" aria-label="Find an invoice" placeholder="Find by patient name or invoice number"
              value={search} onChange={(e) => setSearch(e.target.value)} style={{ marginBottom: "0.75rem" }} />
            {invoices.length === 0 && <p className="muted">Nothing here.</p>}
            <table><tbody>
              {invoices.filter((i) => !search.trim() || `${i.patient_name} ${i.number}`.toLowerCase().includes(search.trim().toLowerCase())).map((i) => (
                <InvoiceRow key={i.id} inv={i} expanded={open === i.id} isBilling={isBilling}
                  role={me?.role} onChanged={load} onToggle={() => setOpen(open === i.id ? null : i.id)} act={act} />
              ))}
            </tbody></table>
          </section>
        )}
      </main>
    </>
  );
}

function InvoiceRow({ inv, expanded, isBilling, role, onToggle, onChanged, act }: {
  inv: Invoice; expanded: boolean; isBilling: boolean; role?: string; onToggle: () => void; onChanged: () => void;
  act: (path: string, body?: unknown) => void;
}) {
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState("card");
  const [ref, setRef] = useState("");
  const router = useRouter();
  const [claimError, setClaimError] = useState("");
  const needsRef = ["card", "eft", "online"].includes(method);
  const canApprove = isBilling || role === "doctor";
  // Medical Schemes Act reg 6: schemes may refuse claims sent after four months from the date of service.
  const claimOpen = inv.status !== "void" && inv.medical_aid_estimate_cents > 0
    && ["not_submitted", "rejected"].includes(inv.claim_status);
  const hasClaim = inv.medical_aid_estimate_cents > 0 || inv.claim_status !== "not_submitted";
  async function openClaim() {
    try { router.push(`/claims?claim=${(await api<{ id: string }>(`/invoices/${inv.id}/claim`)).id}`); }
    catch (e) { setClaimError((e as Error).message); }
  }
  const daysLeft = Math.ceil((new Date(`${inv.claim_deadline}T23:59:59`).getTime() - Date.now()) / 86400000);
  const deadline = claimOpen && (
    <span className={daysLeft < 0 ? "deadline-past" : daysLeft <= 30 ? "deadline-soon" : "muted"}>
      {daysLeft < 0 ? `Claim deadline passed ${formatDate(inv.claim_deadline)}` : `Claim by ${formatDate(inv.claim_deadline)}`}
    </span>
  );

  return (
    <>
      <tr onClick={onToggle} style={{ cursor: "pointer" }} tabIndex={0} aria-expanded={expanded}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onToggle(); } }}>
        <td>{inv.number}</td>
        <td><Link href={`/patients/${inv.patient_id}`} onClick={(e) => e.stopPropagation()}>{inv.patient_name}</Link></td>
        <td>{formatDate(inv.service_date)}</td>
        <td className="num">{rands(inv.total_cents)}</td>
        <td className="num">Balance {rands(inv.balance_cents)}</td>
        <td><Pill s={inv.status} /> {hasClaim && <Pill s={inv.claim_status} prefix="Claim: " />}
          {deadline && <><br /><small>{deadline}</small></>}</td>
      </tr>
      {expanded && (
        <tr><td colSpan={6}>
          <p>Date of service {formatDate(inv.service_date)}. ICD-10: {inv.icd10_codes.join(", ") || "—"}</p>
          {deadline && <p>{deadline}. <span className="muted">Medical aids may refuse claims sent later than four months
            after the date of service.</span></p>}
          {inv.status === "draft" ? <InvoiceItems inv={inv} onSaved={onChanged} /> : <table><tbody>
            {inv.lines.map((l, i) => <tr key={i}><td>{l.code}</td><td>{l.description}</td><td>× {l.quantity}</td>
              <td>{rands(l.unit_cents * l.quantity)}</td></tr>)}
          </tbody></table>}
          {!["partially_paid", "paid", "closed"].includes(inv.claim_status) && <p>{inv.estimate_basis === "not_checked"
            ? <>Claimed from the medical aid: {rands(inv.medical_aid_estimate_cents)}. What the patient pays: <span className="muted">not known until benefits are checked</span></>
            : inv.medical_aid_estimate_cents === 0 ? <>The patient pays {rands(inv.patient_estimate_cents)}</>
              : <>Estimated medical aid portion {rands(inv.medical_aid_estimate_cents)}, estimated patient portion{" "}
                {rands(inv.patient_estimate_cents)} <span className="muted">(from the benefit check, until the medical aid pays)</span></>}</p>}
          {inv.awaiting_medical_aid_cents > 0 && <p>{rands(inv.awaiting_medical_aid_cents)} is still with the medical aid. The patient owes{" "}
            {rands(inv.balance_cents - inv.awaiting_medical_aid_cents)} now.</p>}
          {inv.payments.map((p) => <p key={p.id} className="muted">Paid {rands(p.amount_cents)} by {label(p.method)}
            {p.reference ? ` (${p.reference})` : ""} on {formatDate(p.received_at)}. <Link href={`/receipt/${p.id}`}>{p.method === "credit_note" ? "Credit note" : "Receipt"}</Link></p>)}

          {inv.status === "draft" && (
            <p className="row">
              {canApprove && <button disabled={inv.lines.length === 0} onClick={() => act(`/invoices/${inv.id}/approve`)}>Approve invoice</button>}
              {isBilling && <button className="danger" onClick={() => act(`/invoices/${inv.id}/void`)}>Void</button>}
            </p>
          )}
          {inv.status === "approved" && inv.balance_cents > 0 && (
            <form className="row" onSubmit={(e) => { e.preventDefault();
              act(`/invoices/${inv.id}/payments`, { amount_cents: Math.round(Number(amount) * 100), method, reference: ref || null });
              setAmount(""); setRef(""); }}>
              <input type="number" step="0.01" min="0.01" placeholder="Amount (R)" value={amount}
                onChange={(e) => setAmount(e.target.value)} required />
              <select value={method} onChange={(e) => setMethod(e.target.value)}>
                {["card", "cash", "eft", "online", "medical_aid", "credit_note"].map((m) => <option key={m} value={m}>{label(m)}</option>)}
              </select>
              <input placeholder={needsRef ? "Reference (card slip or EFT ref)" : "Reference (optional)"} value={ref}
                required={needsRef} onChange={(e) => setRef(e.target.value)} />
              <button type="submit">Record payment</button>
            </form>
          )}
          {hasClaim && inv.status !== "void" && (
            <p>{inv.claim_note && <span className="muted">Claim: {inv.claim_note}. </span>}
              <button type="button" className="small secondary" onClick={openClaim}>Open the claim</button>
              {claimError && <span className="error" role="alert"> {claimError}</span>}</p>
          )}
        </td></tr>
      )}
    </>
  );
}
