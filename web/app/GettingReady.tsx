"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import SendPrepLink from "./SendPrepLink";
import { api, formatWhen } from "@/lib/api";
import { READY_STATE, type ReadyItem, type VisitReadiness } from "@/lib/beforeVisit";
import { useLive } from "@/lib/useLive";

/** One line for each thing that isn't done, with a link to where it is put right. */
export function ReadyItems({ items }: { items: ReadyItem[] }) {
  return (
    <ul className="ready-items">
      {items.map((i) => (
        <li key={i.key}>
          <span className={`pill ${READY_STATE[i.state].pill}`}>{READY_STATE[i.state].text}</span>{" "}
          {i.state === "missing" || i.state === "attention" ? <Link href={i.fix_link}>{i.label}</Link> : <strong>{i.label}</strong>}
          <span className="muted">: {i.detail}</span>
        </li>
      ))}
    </ul>
  );
}

/** The visits of the next three days that still need something. */
export default function GettingReady() {
  const [rows, setRows] = useState<VisitReadiness[] | null>(null);
  const load = useCallback(() => { api<VisitReadiness[]>("/getting-ready").then(setRows).catch(() => {}); }, []);
  useEffect(() => { load(); }, [load]);
  useLive(() => load());
  if (!rows?.length) return null;
  return (
    <section className="card">
      <h2>Getting ready for visits</h2>
      <p className="muted">Visits in the next three days that still need something. Patients can do most of it from the link in their booking message.</p>
      {rows.map(({ appointment: a, items }) => {
        const toDo = items.filter((i) => i.state === "missing" || i.state === "attention");
        const walkIn = a.source === "walk_in";
        return (
          <div key={a.id} className="rx">
            <div className="task-head">
              <div><strong><Link href={`/patients/${a.patient_id}`}>{a.patient_name}</Link></strong>{" "}
                <span className="muted">{walkIn ? "walk-in, here now" : formatWhen(a.starts_at)}{a.practitioner_name && `, ${a.practitioner_name}`}</span></div>
              {!walkIn && (
                <div className="buttons">
                  <SendPrepLink appointmentId={a.id} />
                  <Link href={`/getting-ready/${a.id}`}><button className="small">Do it together</button></Link>
                </div>
              )}
            </div>
            <ReadyItems items={toDo} />
          </div>
        );
      })}
    </section>
  );
}
