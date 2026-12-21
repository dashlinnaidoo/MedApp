"use client";

import { useEffect, useState } from "react";
import { api, rands, type Invoice } from "@/lib/api";

type Tariff = { code: string; description: string; amount_cents: number };
type Line = Invoice["lines"][number];

/**
 * Add or remove price list items on a draft invoice. Used when the doctor typed
 * the procedures in words and left the price list codes to reception or billing.
 */
export default function InvoiceItems({ inv, onSaved }: { inv: Invoice; onSaved: () => void }) {
  const [tariffs, setTariffs] = useState<Tariff[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { api<Tariff[]>("/tariffs").then(setTariffs).catch((e) => setError(e.message)); }, []);

  async function save(lines: Line[]) {
    setBusy(true); setError("");
    try {
      await api(`/invoices/${inv.id}`, { method: "PATCH", body: JSON.stringify({ lines }) });
      onSaved();
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  function add(code: string) {
    const t = tariffs.find((x) => x.code === code);
    if (!t) return;
    const same = inv.lines.find((l) => l.code === code && l.unit_cents === t.amount_cents);
    save(same
      ? inv.lines.map((l) => (l === same ? { ...l, quantity: l.quantity + 1 } : l))
      : [...inv.lines, { code: t.code, description: t.description, quantity: 1, unit_cents: t.amount_cents }]);
  }

  return (
    <div style={{ margin: "0.5rem 0" }}>
      {inv.lines.map((l, i) => (
        <p key={`${l.code}-${i}`} style={{ margin: "0.3rem 0" }}>
          <code>{l.code}</code> {l.description} × {l.quantity}, {rands(l.unit_cents * l.quantity)}{" "}
          <button type="button" className="small secondary" disabled={busy} aria-label={`Remove ${l.description}`}
            onClick={() => save(inv.lines.filter((_, j) => j !== i))}>Remove</button>
        </p>
      ))}
      <select aria-label="Add a price list item" value="" disabled={busy} style={{ maxWidth: 420 }} onChange={(e) => add(e.target.value)}>
        <option value="">Add a price list item…</option>
        {tariffs.map((t) => <option key={t.code} value={t.code}>{t.code} {t.description}, {rands(t.amount_cents)}</option>)}
      </select>
      {error && <p className="error">{error}</p>}
    </div>
  );
}
