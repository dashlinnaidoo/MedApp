"use client";

import { useCallback, useEffect, useState } from "react";
import StaffNav from "../StaffNav";
import ClaimPanel from "./ClaimPanel";
import SchemePayment from "./SchemePayment";
import { api, formatDate, rands } from "@/lib/api";
import { CLAIM_WORDS, type Claim, type ClaimSummary } from "@/lib/claims";
import { useLive } from "@/lib/useLive";
import { useStaff } from "@/lib/useStaff";

/*
 * The claims centre. Staff send every claim to the scheme themselves; this page
 * keeps what was sent, what the scheme said and what still needs somebody.
 */

type List = "attention" | "to_send" | "waiting" | "accepted" | "rejected" | "all" | "finished";
const TILES: [Exclude<List, "attention" | "all" | "finished">, string][] = [["to_send", "Ready to send"], ["waiting", "Waiting for the scheme"],
  ["accepted", "Accepted"], ["rejected", "Rejected or paid short"]];
const NOTHING: Record<List, string> = {
  attention: "Nothing needs attention. New claims to send are under Ready to send.", to_send: "Every claim has been sent.",
  waiting: "No claims are waiting for an answer.", accepted: "No accepted claims are waiting for payment.",
  rejected: "No claims are rejected or paid short.", all: "There are no open claims.", finished: "No finished claims yet.",
};
const HEADINGS: Record<List, string> = { attention: "Needs attention", to_send: "Ready to send", waiting: "Waiting for the scheme",
  accepted: "Accepted, waiting for payment", rejected: "Rejected or paid short", all: "All open claims", finished: "Finished" };

export default function ClaimsPage() {
  const me = useStaff();
  const [list, setList] = useState<List>("attention");
  const [mine, setMine] = useState(false);
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<Claim[] | null>(null);
  const [totals, setTotals] = useState<ClaimSummary | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  // Goes up with every reload, so an open claim reloads too.
  const [version, setVersion] = useState(0);
  // The claims that start ticked in the payment form, or null while it is closed.
  const [paying, setPaying] = useState<Claim | "any" | null>(null);
  const [error, setError] = useState("");
  const isBilling = !!me && ["billing_admin", "practice_manager", "system_admin"].includes(me.role);

  // A task links straight to its claim.
  useEffect(() => { setOpen(new URLSearchParams(window.location.search).get("claim")); }, []);

  const load = useCallback(async () => {
    const query = new URLSearchParams({ ...(list === "all" ? {} : { status: list }), ...(mine ? { mine: "true" } : {}), ...(q.trim() ? { q: q.trim() } : {}) });
    try {
      const found = await api<Claim[]>(`/claims?${query}`);
      setRows(found);
      setTotals(await api<ClaimSummary>("/claims/summary"));
      setVersion((n) => n + 1);
      setError("");
    } catch (e) { setError((e as Error).message); }
  }, [list, mine, q]);
  useEffect(() => {
    if (!me) return;
    const t = setTimeout(load, q ? 250 : 0);
    return () => clearTimeout(t);
  }, [me, load, q]);
  useLive((e) => { if (e.type === "claims.changed") load(); }, !!me);

  function show(next: List) { setRows(null); setOpen(null); setList(next); }

  if (!me) return (<><StaffNav me={null} /><main><p className="muted">Loading…</p></main></>);
  // The open claim stays on the page when it moves to another list.
  const elsewhere = open && rows && !rows.some((r) => r.id === open);
  return (
    <>
      <StaffNav me={me} />
      <main>
        <div className="page-head">
          <div>
            <h1>Claims</h1>
            <p className="muted">Send each claim to the scheme yourself, then keep track of it here until it is paid.</p>
          </div>
          {isBilling && !paying && <button onClick={() => setPaying("any")}>Enter scheme payment</button>}
        </div>
        {error && <p className="alert" role="alert">{error}</p>}
        {paying && <SchemePayment first={paying === "any" ? null : paying} onClose={(saved) => { setPaying(null); if (saved) load(); }} />}

        <div className="tiles" role="group" aria-label="Show claims">
          {TILES.map(([k, text]) => (
            <button key={k} className="tile" aria-pressed={list === k} onClick={() => show(k)}>
              <b>{totals ? totals[k].count : "…"}</b><span>{text}</span><small>{totals ? rands(totals[k].cents) : ""}</small>
            </button>
          ))}
        </div>
        <div className="chips" role="group" aria-label="More lists" style={{ marginBottom: "1rem" }}>
          <button aria-pressed={list === "attention"} onClick={() => show("attention")}>Needs attention{totals ? ` (${totals.attention})` : ""}</button>
          <button aria-pressed={list === "all"} onClick={() => show("all")}>All open</button>
          <button aria-pressed={list === "finished"} onClick={() => show("finished")}>Finished</button>
          <button aria-pressed={mine} onClick={() => { setRows(null); setMine(!mine); }}>Only mine</button>
        </div>

        {elsewhere && (
          <section className="card"><ClaimPanel id={open} version={version} me={me} heading onChanged={load} onPay={setPaying} onClose={() => setOpen(null)} /></section>
        )}
        <section className="card">
          <h2>{HEADINGS[list]} {rows && <span className="pill">{rows.length}</span>}</h2>
          <input type="search" aria-label="Find a claim" placeholder="Find by patient, invoice, scheme, member number or reference" value={q}
            onChange={(e) => setQ(e.target.value)} style={{ marginBottom: "0.75rem" }} />
          {rows === null && !error && <p className="muted">Loading…</p>}
          {rows?.length === 0 && <p style={{ margin: 0 }}>{q.trim() ? "No claims match that." : mine ? "None of these are yours." : NOTHING[list]}</p>}
          {rows?.map((c) => (
            <div key={c.id} className={`task ${c.attention ? "p-high" : ""}`}>
              <div className="task-head">
                <div>
                  <strong>{c.patient_name}</strong> <span className={`pill s-${c.status}`}>{CLAIM_WORDS[c.status]}</span>{" "}
                  {/* The status already says rejected or paid short. */}
                  {c.attention && !["rejected", "part_paid", "needs_correction"].includes(c.status) && <span className="pill s-pending">{c.attention}</span>}
                  <div className="muted">{c.scheme || "No scheme"}, {c.invoice_number}, seen {formatDate(c.service_date)}
                    {c.owner_name && `. With ${c.owner_name}`}</div>
                  <div>{["paid", "closed"].includes(c.status) || open === c.id ? "" : c.next_step}</div>
                </div>
                <div className="buttons">
                  <strong>{rands(["paid", "closed"].includes(c.status) ? c.claimed_cents : c.outstanding_cents)}</strong>
                  <button className="small secondary" aria-expanded={open === c.id} aria-label={`${open === c.id ? "Close" : "Open"} the claim for ${c.patient_name}`}
                    onClick={() => setOpen(open === c.id ? null : c.id)}>{open === c.id ? "Close" : "Open"}</button>
                </div>
              </div>
              {open === c.id && <ClaimPanel id={c.id} version={version} me={me} onChanged={load} onPay={setPaying} />}
            </div>
          ))}
        </section>
      </main>
    </>
  );
}
