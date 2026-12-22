"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import StaffNav from "../StaffNav";
import UrgentTimes from "../UrgentTimes";
import WorkCalendar from "../WorkCalendar";
import { api, type Practitioner } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

/** A doctor's own calendar. The practice manager opens a doctor's with /calendar?staff=<id>. */
export default function CalendarPage() {
  const me = useStaff();
  const [staff, setStaff] = useState<Practitioner | null>(null);
  const [asked, setAsked] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    if (!me) return;
    const id = new URLSearchParams(window.location.search).get("staff");
    setAsked(id);
    if (id && id !== me.id) api<Practitioner[]>("/staff").then((r) => setStaff(r.find((s) => s.id === id) ?? null)).catch(() => {});
  }, [me]);
  const other = !!asked && asked !== me?.id;
  return (
    <>
      <StaffNav me={me} />
      <main style={{ maxWidth: 860 }}>
        <h1>{other ? `Calendar${staff ? `: ${staff.full_name}` : ""}` : "My calendar"}</h1>
        {other && <p><Link href="/staff">Back to practice and staff</Link></p>}
        {me && asked !== undefined && (!other || staff) && (<>
          <WorkCalendar staffId={asked ?? me.id} name={other ? staff!.full_name : undefined} />
          <UrgentTimes staffId={asked ?? me.id} />
        </>)}
      </main>
    </>
  );
}
