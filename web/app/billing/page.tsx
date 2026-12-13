"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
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
            {invoices.length === 0 && <p className="muted">Nothing here.</p>}
            <table><tbody>
              {invoices.map((i) => (
                <InvoiceRow key={i.id} inv={i} expanded={open === i.id} isBilling={isBilling}
                  role={me?.role} onToggle={() => setOpen(open === i.id ? null : i.id)} act={act} />
              ))}
            </tbody></table>
          </section>
        )}
      </main>
    </>
  );
}

function InvoiceRow({ inv, expanded, isBilling, role, onToggle, act }: {
  inv: Invoice; expanded: boolean; isBilling: boolean; role?: string; onToggle: () => void;
  act: (path: string, body?: unknown) => void;
}) {
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState("card");
  const [ref, setRef] = useState("");
  const canApprove = isBilling || role === "doctor";

  return (
    <>
      <tr onClick={onToggle} style={{ cursor: "pointer" }}>
        <td>{inv.number}</td>
        <td><Link href={`/patients/${inv.patient_id}`} onClick={(e) => e.stopPropagation()}>{inv.patient_name}</Link></td>
        <td>{formatDate(inv.created_at)}</td>
        <td>{rands(inv.total_cents)}</td>
        <td>Balance {rands(inv.balance_cents)}</td>
        <td><span className="pill">{inv.status}</span> <span className="pill">claim: {label(inv.claim_status)}</span></td>
      </tr>
      {expanded && (
        <tr><td colSpan={6}>
          <p>ICD-10: {inv.icd10_codes.join(", ") || "—"}</p>
          <table><tbody>
            {inv.lines.map((l, i) => <tr key={i}><td>{l.code}</td><td>{l.description}</td><td>× {l.quantity}</td>
              <td>{rands(l.unit_cents * l.quantity)}</td></tr>)}
          </tbody></table>
          <p>Estimated medical aid portion {rands(inv.medical_aid_estimate_cents)} · estimated patient portion{" "}
            {rands(inv.patient_estimate_cents)} <span className="muted">(estimates until the medical aid responds)</span></p>
          {inv.payments.map((p) => <p key={p.id} className="muted">Paid {rands(p.amount_cents)} by {label(p.method)}
            {p.reference ? ` (${p.reference})` : ""} on {formatDate(p.received_at)}</p>)}

          {inv.status === "draft" && (
            <p className="row">
              {canApprove && <button onClick={() => act(`/invoices/${inv.id}/approve`)}>Approve invoice</button>}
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
              <input placeholder="Reference (optional)" value={ref} onChange={(e) => setRef(e.target.value)} />
              <button type="submit">Record payment</button>
            </form>
          )}
          {inv.status === "approved" && isBilling && (
            <p className="row">
              <span>Medical aid claim:</span>
              {["submitted", "accepted", "rejected"].map((s) => (
                <button key={s} className="small secondary" onClick={() => act(`/invoices/${inv.id}/claim-status`, { claim_status: s })}>
                  Mark {s}</button>
              ))}
            </p>
          )}
        </td></tr>
      )}
    </>
  );
}
