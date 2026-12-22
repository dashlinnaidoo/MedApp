"use client";

import Link from "next/link";
import { Fragment, useCallback, useEffect, useState } from "react";
import ClaimSentForm from "../ClaimSentForm";
import InvoiceItems from "../InvoiceItems";
import Pill from "../Pill";
import StaffNav from "../StaffNav";
import VisitTasks from "../VisitTasks";
import { MoveList, moveLink } from "../WorkCalendar";
import {
  API_URL, BILL_TO, TIME_ZONE, api, formatTime, getToken, label, rands,
  type Appointment, type FrontDeskVisit, type Patient, type QueueEntry, type Role,
} from "@/lib/api";
import { CANCEL_REASONS } from "@/lib/options";
import { useStaff } from "@/lib/useStaff";

const localDay = (d = new Date()) => d.toLocaleDateString("en-CA", { timeZone: TIME_ZONE });
const shiftDay = (day: string, n: number) => {
  const d = new Date(`${day}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10);
};

const NEXT_STEP: Record<string, { label: string; status: string } | undefined> = {
  booked: { label: "Check in", status: "checked_in" },
  confirmed: { label: "Check in", status: "checked_in" },
};

export default function ReceptionDashboard() {
  const me = useStaff();
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [queue, setQueue] = useState<QueueEntry[]>([]);
  const [error, setError] = useState("");
  const [day, setDay] = useState(localDay());
  const [cancelling, setCancelling] = useState<string | null>(null);
  const [cancelReason, setCancelReason] = useState(CANCEL_REASONS[0]);
  const [visitOpen, setVisitOpen] = useState<string | null>(null);
  const isToday = day === localDay();
  const [visits, setVisits] = useState<FrontDeskVisit[]>([]);
  const [toVerify, setToVerify] = useState<{ patient: Patient; starts_at: string; has_medical_aid: boolean }[]>([]);
  const [toMove, setToMove] = useState<Appointment[]>([]);
  const [room, setRoom] = useState("");
  const deskRole = me && ["receptionist", "billing_admin", "practice_manager", "system_admin"].includes(me.role);

  const load = useCallback(async () => {
    try {
      const [a, q] = await Promise.all([
        api<Appointment[]>(`/appointments?day=${day}T10:00:00`),
        api<QueueEntry[]>("/appointments/queue"),
      ]);
      setAppointments(a);
      setQueue(q);
      api<Appointment[]>("/appointments/to-move").then(setToMove).catch(() => {});
      if (deskRole) {
        const [v, tv] = await Promise.all([
          api<FrontDeskVisit[]>(`/front-desk/visits?day=${day}T10:00:00`),
          api<{ patient: Patient; starts_at: string; has_medical_aid: boolean }[]>("/patients/to-verify"),
        ]);
        setVisits(v); setToVerify(tv);
      }
    } catch (err) {
      setError((err as Error).message);
    }
  }, [day, deskRole]);

  useEffect(() => {
    const token = getToken();
    if (!me || !token) return;
    load();
    // Live updates: any queue change on any screen refreshes this one.
    const ws = new WebSocket(`${API_URL.replace(/^http/, "ws")}/ws/queue?token=${token}`);
    ws.onmessage = () => load();
    const ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25_000);
    return () => { clearInterval(ping); ws.close(); };
  }, [load, me]);

  async function setStatus(a: Appointment, status: string, reason?: string) {
    setError("");
    try {
      await api(`/appointments/${a.id}/status`, { method: "PATCH", body: JSON.stringify({ status, reason }) });
    } catch (e) { setError((e as Error).message); }
    setCancelling(null);
    load();
  }

  async function post(path: string, body?: unknown) {
    setError("");
    try {
      await api(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
    } catch (e) { setError((e as Error).message); }
    load();
  }

  const clinician = me?.role === "doctor" || me?.role === "nurse";
  const isNurse = me?.role === "nurse";
  const [toReview, setToReview] = useState(0);
  useEffect(() => {
    if (clinician) api<unknown[]>("/results/unreviewed").then((r) => setToReview(r.length)).catch(() => {});
  }, [clinician]);
  const count = (s: string) => appointments.filter((a) => a.status === s).length;

  // Until the staff member is loaded there is nothing to show. Drawing today's date
  // before that would clash with the date the page was built on.
  if (!me) return (<><StaffNav me={null} /><main><p className="muted">Loading…</p></main></>);

  return (
    <>
      <StaffNav me={me} />
      <main>
        <div className="page-head">
          <div>
            <h1>{isToday ? "Today" : "Day sheet"}</h1>
            <p className="muted">{new Date(`${day}T12:00:00`).toLocaleDateString("en-ZA", { weekday: "long", day: "numeric", month: "long" })}. Updates live as patients arrive.</p>
            <span className="row" style={{ gap: "0.4rem" }}>
              <button className="secondary small" style={{ flex: "0 0 auto" }} onClick={() => setDay(shiftDay(day, -1))}>‹ Previous day</button>
              <input type="date" aria-label="Show day" value={day} style={{ flex: "0 0 170px" }} onChange={(e) => e.target.value && setDay(e.target.value)} />
              <button className="secondary small" style={{ flex: "0 0 auto" }} onClick={() => setDay(shiftDay(day, 1))}>Next day ›</button>
              {!isToday && <button className="small" style={{ flex: "0 0 auto" }} onClick={() => setDay(localDay())}>Today</button>}
            </span>
          </div>
          <Link href="/book"><button>Book or add a walk-in</button></Link>
        </div>
        {error && <p className="alert">{error}</p>}
        {clinician && toReview > 0 && (
          <p className="notice"><strong>{toReview} result{toReview > 1 ? "s" : ""} to review.</strong>{" "}
            <Link href="/results">Open results</Link></p>
        )}
        <div className="flow" aria-label="Patient flow">
          <div><b>{count("booked") + count("confirmed")}</b><span>Still to arrive</span></div>
          <div className="waiting"><b>{count("checked_in")}</b><span>Waiting</span></div>
          <div className="clin"><b>{count("with_nurse")}</b><span>With nurse</span></div>
          <div className="waiting"><b>{count("ready_for_doctor")}</b><span>Ready for doctor</span></div>
          <div className="clin"><b>{count("with_doctor")}</b><span>With doctor</span></div>
          <div className="done"><b>{count("completed")}</b><span>Seen</span></div>
        </div>

        {toMove.length > 0 && (
          <section className="card">
            <h2>Bookings to move</h2>
            <p className="muted">{me.role === "doctor" ? "Your patients who" : "These patients"} are still booked at a time that is now closed: a day off, changed hours,
              a public holiday or a practice closure. Phone them, then move the booking. They get no reminder until it is moved.</p>
            <MoveList rows={toMove} />
          </section>
        )}

        {deskRole && toVerify.length > 0 && (
          <section className="card">
            <h2>Medical aid to verify</h2>
            <p className="muted">Patients coming in over the next week. Check the details against their card photo, then press Verify on their page.</p>
            <table>
              <thead><tr><th>Appointment</th><th>Patient</th><th>Medical aid</th><th /></tr></thead>
              <tbody>
                {toVerify.map((t) => (
                  <tr key={t.patient.id}>
                    <td>{new Date(t.starts_at).toLocaleDateString("en-ZA", { weekday: "short", day: "numeric", month: "short", timeZone: TIME_ZONE })} {formatTime(t.starts_at)}</td>
                    <td>{t.patient.first_name} {t.patient.last_name}</td>
                    <td>{t.has_medical_aid ? `${t.patient.medical_aid_scheme ?? ""} ${t.patient.medical_aid_number ?? ""}` : <span className="muted">None given (private, or ask the patient)</span>}</td>
                    <td><Link href={`/patients/${t.patient.id}#medical-aid`}><button className="small">{t.has_medical_aid ? "Check card" : "Open"}</button></Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}

        <section className="card">
          <div className="page-head" style={{ marginBottom: 0 }}>
            <h2>Waiting room</h2>
            {clinician && (
              <span style={{ flex: "0 0 200px" }}>
                <input aria-label="Your room" placeholder={isNurse ? "Your room, e.g. Room 2" : "Your room, e.g. Room 4"}
                  value={room} onChange={(e) => setRoom(e.target.value)} />
              </span>
            )}
          </div>
          {clinician && <p className="muted">Call in sends the patient a message on their phone telling them where to go.</p>}
          {queue.length === 0 ? <p className="muted">Nobody waiting.</p> : (
            <table>
              <thead><tr><th>Order</th><th>Patient</th><th>Status</th><th>Expected wait</th><th /></tr></thead>
              <tbody>
                {queue.map((q, i) => {
                  const a = q.appointment;
                  const canCall = isNurse ? a.status === "checked_in" : ["checked_in", "ready_for_doctor"].includes(a.status);
                  return (
                    <tr key={a.id} className={`stripe s-${a.status}`}>
                      <td>{i + 1}</td>
                      <td><Link href={`/patients/${a.patient_id}`}>{q.patient_name}</Link>
                        {a.practitioner_name && <div className="muted">{a.practitioner_name}</div>}
                        {a.called_by_name && a.status === "with_nurse" && <div className="muted">Called by {a.called_by_name}</div>}</td>
                      <td><Pill s={a.status} /></td>
                      <td>{q.estimated_wait_minutes === 0 ? "Next" : `About ${q.estimated_wait_minutes} min`}</td>
                      <td style={{ whiteSpace: "nowrap" }}>{clinician && (<>
                        {canCall && <button className="small" onClick={() => post(`/appointments/${a.id}/call`, { room: room || null })}>Call in</button>}{" "}
                        <Link href={`/consult/${a.id}`}>
                          <button className={canCall ? "small secondary" : "small"}>{isNurse ? "Take vitals" : "Consult"}</button>
                        </Link>
                      </>)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </section>

        {deskRole && (
          <section className="card">
            <h2>Seen {isToday ? "today" : "on this day"}: notes and billing</h2>
            {visits.length === 0 && <p className="muted">When a doctor signs a visit it appears here, with the notes and how to bill it.</p>}
            {visits.map((v) => <VisitForBilling key={v.consultation_id} v={v} role={me.role} onPost={post} onChanged={load} />)}
          </section>
        )}

        <section className="card">
          <h2>Day sheet</h2>
          {appointments.length === 0 && <p className="muted">No appointments {isToday ? "today" : "on this day"}.</p>}
          <div className="table-wrap"><table className="day-sheet">
            <thead><tr><th>Time</th><th>Patient</th><th>Visit</th><th>Check-in code</th><th>Booked via</th><th>Status</th><th /></tr></thead>
            <tbody>
              {appointments.map((a) => {
                const next = NEXT_STEP[a.status];
                return (
                  <Fragment key={a.id}>
                  <tr className={`stripe s-${a.status}`}>
                    <td>{formatTime(a.starts_at)}</td>
                    <td><Link href={`/patients/${a.patient_id}`}>{a.patient_name}</Link>
                      {a.has_medical_aid && !a.medical_aid_verified && !["completed", "cancelled", "no_show"].includes(a.status) && (
                        <div><Link href={`/patients/${a.patient_id}#medical-aid`} className="pill s-pending">Medical aid not verified</Link></div>
                      )}</td>
                    <td>{a.consultation_type}{a.practitioner_name && <div className="muted">{a.practitioner_name}</div>}</td>
                    <td><code>{a.reference}</code></td>
                    <td className="muted">{label(a.source)}</td>
                    <td><Pill s={a.status} /></td>
                    <td>
                      {cancelling === a.id ? (
                        <span className="row" style={{ gap: "0.4rem" }}>
                          <select aria-label="Why cancel?" value={cancelReason} style={{ minWidth: 190 }} onChange={(e) => setCancelReason(e.target.value)}>
                            {CANCEL_REASONS.map((r) => <option key={r}>{r}</option>)}
                          </select>
                          <button className="small danger" style={{ flex: "0 0 auto" }} onClick={() => setStatus(a, "cancelled", cancelReason)}>Cancel booking</button>
                          <button className="small secondary" style={{ flex: "0 0 auto" }} onClick={() => setCancelling(null)}>Keep</button>
                        </span>
                      ) : (<>
                        {next && isToday && <button className="small" onClick={() => setStatus(a, next.status)}>{next.label}</button>}
                        {next && isToday && <button className="small secondary" style={{ marginLeft: 6 }} onClick={() => setStatus(a, "no_show")}>Didn&apos;t arrive</button>}
                        {next && <Link href={moveLink(a)} style={{ marginLeft: 6 }}>Move</Link>}
                        {next && <a href="#" className="muted" style={{ marginLeft: 8 }} onClick={(e) => { e.preventDefault(); setCancelling(a.id); setCancelReason(CANCEL_REASONS[0]); }}>Cancel</a>}
                      </>)}
                      {a.status === "no_show" && isToday && (
                        <button className="small secondary" onClick={() => setStatus(a, "checked_in")}>Arrived late: check in</button>
                      )}
                      {a.status === "with_doctor" && isToday && (
                        <button className="small secondary" style={{ marginRight: 6 }} onClick={() => setStatus(a, "checked_in")}>Back to waiting room</button>
                      )}
                      {clinician && ["checked_in", "with_nurse", "ready_for_doctor", "with_doctor"].includes(a.status) && (
                        <Link href={`/consult/${a.id}`}><button className="small">Open</button></Link>
                      )}{" "}
                      <button className="small secondary" aria-expanded={visitOpen === a.id}
                        onClick={() => setVisitOpen(visitOpen === a.id ? null : a.id)}>{visitOpen === a.id ? "Hide tasks" : "Tasks and history"}</button>
                    </td>
                  </tr>
                  {visitOpen === a.id && <tr><td colSpan={7}><VisitTasks appointmentId={a.id} /></td></tr>}
                  </Fragment>
                );
              })}
            </tbody>
          </table></div>
        </section>
      </main>
    </>
  );
}


/** One signed visit: the doctor's notes and billing instructions, and the buttons to bill it. */
function VisitForBilling({ v, role, onPost, onChanged }: { v: FrontDeskVisit; role: Role; onPost: (path: string) => Promise<void>; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [claiming, setClaiming] = useState(false);
  const inv = v.invoice;
  const sent = inv && ["submitted", "pending", "accepted", "paid", "partially_paid", "closed"].includes(inv.claim_status);
  const finalised = inv && inv.status === "approved";
  const needsItems = inv?.status === "draft" && inv.lines.length === 0;
  return (
    <div className="rx">
      <div className="row" style={{ alignItems: "flex-start" }}>
        <div style={{ flex: "2 1 260px" }}>
          <strong><Link href={`/patients/${v.patient_id}`}>{v.patient_name}</Link></strong>{" "}
          <span className="muted">seen by {v.doctor_name}{v.signed_at ? ` at ${formatTime(v.signed_at)}` : ""}</span>
          <div>Bill to: <strong>{v.bill_to ? BILL_TO[v.bill_to] : "Not stated"}</strong>
            {v.bill_to === "medical_aid" && (
              <span className="muted"> {v.medical_aid_scheme} {v.medical_aid_plan} {v.medical_aid_number}{v.dependant_code ? ` (dep ${v.dependant_code})` : ""}
                {!v.medical_aid_verified && <> <Link href={`/patients/${v.patient_id}#medical-aid`} className="pill s-pending">not verified</Link></>}</span>
            )}</div>
          {v.billing_note && <div style={{ whiteSpace: "pre-wrap" }}>Doctor&apos;s billing message: <em>{v.billing_note}</em></div>}
          {v.procedures_note && <div style={{ whiteSpace: "pre-wrap" }}>Procedures: <strong>{v.procedures_note}</strong></div>}
          <div className="muted">
            {v.diagnoses.map((d) => `${d.code} ${d.description}`).join("; ")}
            {v.procedures.length > 0 && `${v.diagnoses.length ? " · " : ""}${v.procedures.map((p) => `${p.code} ${p.description}${p.quantity > 1 ? ` x${p.quantity}` : ""}`).join(", ")}`}
          </div>
        </div>
        <div style={{ flex: "1 1 220px", textAlign: "right" }}>
          {!inv && <span className="muted">No invoice (no charge)</span>}
          {inv && <div><strong>{rands(inv.total_cents)}</strong> <Pill s={inv.status} /> {inv.claim_status !== "not_submitted" && <Pill s={inv.claim_status} prefix="Claim " />}</div>}
          {inv && inv.balance_cents > 0 && finalised && <div className="muted">Balance {rands(inv.balance_cents)}</div>}
          <p className="row" style={{ justifyContent: "flex-end", margin: "0.4rem 0 0" }}>
            <button className="small secondary" onClick={() => setOpen(!open)}>{open ? "Hide notes" : "Read notes"}</button>
            {inv && !needsItems && !sent && v.medical_aid_number && v.bill_to !== "private" && !(finalised && inv.balance_cents === 0) && (
              <button className="small" aria-expanded={claiming} onClick={() => setClaiming(!claiming)}>Mark claim as sent</button>
            )}
            {inv && !needsItems && !finalised && (v.bill_to === "private" || !v.medical_aid_number) && (
              <button className="small" onClick={() => onPost(`/invoices/${inv.id}/bill-patient`)}>Bill the patient</button>
            )}
            {inv && <Link href="/billing">Billing</Link>}
          </p>
        </div>
      </div>
      {claiming && inv && !sent && (
        <ClaimSentForm invoiceId={inv.id} role={role} onCancel={() => setClaiming(false)} onDone={() => { setClaiming(false); onChanged(); }} />
      )}
      {inv?.status === "draft" && (
        <div style={{ marginTop: "0.5rem" }}>
          {needsItems && <p style={{ margin: 0 }}><strong>No prices yet.</strong> Add the items for
            {v.procedures_note ? " the procedures above" : " this visit"}, then bill it.</p>}
          {(needsItems || open) && <InvoiceItems inv={inv} onSaved={onChanged} />}
        </div>
      )}
      {open && (
        <div style={{ marginTop: "0.5rem" }}>
          {v.symptoms && <p><strong>Reason for visit:</strong> {v.symptoms}</p>}
          <p style={{ whiteSpace: "pre-wrap" }}><strong>Doctor&apos;s notes:</strong> {v.notes || <span className="muted">None written</span>}</p>
          {!!v.sick_note_days && <p><strong>Sick note:</strong> {v.sick_note_days} day{v.sick_note_days > 1 ? "s" : ""}</p>}
          {v.follow_up && <p><strong>Follow-up:</strong> {v.follow_up}</p>}
        </div>
      )}
    </div>
  );
}
