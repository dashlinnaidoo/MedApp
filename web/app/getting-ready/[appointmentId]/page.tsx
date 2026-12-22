"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ReadyItems } from "../../GettingReady";
import PrepSteps from "../../PrepSteps";
import SendPrepLink from "../../SendPrepLink";
import StaffNav from "../../StaffNav";
import { api, formatWhen } from "@/lib/api";
import type { VisitReadiness } from "@/lib/beforeVisit";
import { useLive } from "@/lib/useLive";
import { useStaff } from "@/lib/useStaff";

/** Everything one visit needs, and the steps reception can do with the patient. */
export default function GettingReadyForVisit() {
  const { appointmentId } = useParams<{ appointmentId: string }>();
  const me = useStaff();
  const [ready, setReady] = useState<VisitReadiness | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    api<VisitReadiness>(`/appointments/${appointmentId}/readiness`).then(setReady).catch((e) => setError(e.message));
  }, [appointmentId]);
  useEffect(() => { if (me) load(); }, [me, load]);
  useLive(() => load(), !!me);
  const appt = ready?.appointment;

  return (
    <>
      <StaffNav me={me} />
      <main style={{ maxWidth: 1080 }}>
        <p style={{ margin: 0 }}><Link href="/reception">Back to today</Link></p>
        <h1>Getting ready{appt && <>: {appt.patient_name}</>}</h1>
        {appt && <p className="muted">{formatWhen(appt.starts_at)}{appt.practitioner_name && ` with ${appt.practitioner_name}`}, {appt.consultation_type}</p>}
        {error && <p className="alert" role="alert">{error}</p>}
        {ready && (
          <section className="card">
            <div className="task-head">
              <div><h2>{ready.ready ? "Ready for the visit" : "Still needed"}</h2></div>
              <div className="buttons"><SendPrepLink appointmentId={appointmentId} /></div>
            </div>
            <ReadyItems items={ready.items} />
          </section>
        )}
        {ready && (<>
          <h2>Do the steps with the patient</h2>
          <p className="muted">For someone at the desk or on the phone who can&apos;t use the link.</p>
          <PrepSteps base={`/appointments/${appointmentId}/prep`} staff onChanged={load} />
        </>)}
      </main>
    </>
  );
}
