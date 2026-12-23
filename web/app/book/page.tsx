"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import StaffNav from "../StaffNav";
import PatientPicker from "../PatientPicker";
import WaitingList from "../WaitingList";
import { TIME_ZONE, api, formatTime, formatWhen, type Appointment, type Patient, type Practitioner } from "@/lib/api";
import type { VisitType } from "@/lib/beforeVisit";
import { VISIT_TYPES } from "@/lib/options";
import { useStaff } from "@/lib/useStaff";

// Used until the practice has set up its own kinds of visit.
const TYPES = [...VISIT_TYPES.slice(0, 2), "New patient", "Chronic review", ...VISIT_TYPES.slice(2)];

function todayLocal() {
  // YYYY-MM-DD in the practice's time zone.
  return new Date().toLocaleDateString("en-CA", { timeZone: TIME_ZONE });
}

export default function Book() {
  const me = useStaff();
  const [patient, setPatient] = useState<Patient | null>(null);
  const [doctors, setDoctors] = useState<Practitioner[]>([]);
  const [doctorId, setDoctorId] = useState("");
  const [day, setDay] = useState(todayLocal());
  const [types, setTypes] = useState<string[]>(TYPES);
  const [type, setType] = useState(TYPES[0]);
  const [urgent, setUrgent] = useState<string[]>([]);
  const [tries, setTries] = useState(0);
  const [source, setSource] = useState("phone_call");
  const [slots, setSlots] = useState<string[]>([]);
  const [closed, setClosed] = useState("");
  const [done, setDone] = useState<Appointment | null>(null);
  const [error, setError] = useState("");
  // /book?reschedule=<appointment id> cancels the old booking once the new one is made.
  const [reschedule, setReschedule] = useState<string | null>(null);

  useEffect(() => {
    if (!me) return;
    api<Practitioner[]>("/practitioners").then((d) => {
      setDoctors(d);
      const asked = new URLSearchParams(window.location.search).get("doctor");
      const first = d.find((x) => x.id === asked) ?? d[0];
      if (first) setDoctorId(first.id);
    });
    const q = new URLSearchParams(window.location.search);
    const pid = q.get("patient");
    if (pid) api<Patient>(`/patients/${pid}`).then(setPatient).catch(() => {});
    const t = q.get("type");
    if (t) setType(t);
    api<VisitType[]>("/visit-types").then((all) => {
      const names = all.filter((x) => x.active).map((x) => x.name);
      if (!names.length) return;
      setTypes(names);
      if (!t) setType(names[0]);
    }).catch(() => {});
    setReschedule(q.get("reschedule"));
  }, [me]);

  useEffect(() => {
    if (!doctorId || !day) return;
    let current = true;
    const times = `practitioner_id=${doctorId}&day=${day}&visit_type=${encodeURIComponent(type)}`;
    api<string[]>(`/availability?${times}`).then((r) => { if (current) setSlots(r); }).catch(() => { if (current) setSlots([]); });
    api<string[]>(`/availability/urgent?${times}`).then((r) => { if (current) setUrgent(r); }).catch(() => { if (current) setUrgent([]); });
    setClosed("");
    api<{ reason: string | null }>(`/availability/closed?practitioner_id=${doctorId}&day=${day}`)
      .then((r) => { if (current) setClosed(r.reason ?? ""); }).catch(() => {});
    return () => { current = false; };
  }, [doctorId, day, type, done, tries]);

  async function book(startsAt: string, src: string) {
    setError("");
    try {
      const appt = await api<Appointment>("/appointments", {
        method: "POST",
        body: JSON.stringify({ patient_id: patient!.id, starts_at: startsAt, practitioner_id: doctorId || null,
          consultation_type: type, source: src, replaces_id: reschedule,
          only_if_open: src !== "walk_in" }),
      });
      setReschedule(null);
      setDone(appt);
    } catch (err) { setError((err as Error).message); setTries((n) => n + 1); }
  }

  return (
    <>
      <StaffNav me={me} />
      <main style={{ maxWidth: 820 }}>
        <h1>{reschedule ? "Move an appointment" : "Book an appointment"}</h1>
        {reschedule && !done && <p className="notice">Pick the new time. The old booking is cancelled when you do.</p>}
        {done && (
          <div className="card">
            {done.source === "walk_in" ? (
              <p className="ok">{done.patient_name} is in the waiting room{done.practitioner_name ? ` for ${done.practitioner_name}` : ""}.</p>
            ) : (<>
              <p className="ok">Booked {done.patient_name}{done.practitioner_name ? ` with ${done.practitioner_name}` : ""} for {formatWhen(done.starts_at)}.
                Booking code <strong>{done.reference}</strong>.</p>
              <p className="muted">The patient is notified the way they prefer. If they have no phone, give them the
                printed card.</p>
            </>)}
            <p className="row">
              {done.source === "walk_in" ? <Link href="/reception"><button>Back to today</button></Link>
                : <button onClick={() => window.print()}>Print appointment card</button>}
              <button className="secondary" onClick={() => { setDone(null); setPatient(null); }}>Book another</button>
            </p>
          </div>
        )}

        {!done && (
          <section className="card">
            <h2>1. Patient</h2>
            {patient ? (
              <p>{patient.first_name} {patient.last_name}{" "}
                <span className={`pill ${patient.medical_aid_scheme ? "s-approved" : ""}`}>
                  {patient.medical_aid_scheme ? `${patient.medical_aid_scheme}${patient.medical_aid_plan ? ` ${patient.medical_aid_plan}` : ""}` : "Cash / private"}
                </span>{" "}
                <button className="small secondary" onClick={() => setPatient(null)}>Change</button></p>
            ) : (
              <>
                <PatientPicker onPick={setPatient} />
                <p className="muted">New patient? <Link href="/patients/new">Register them first</Link>.</p>
              </>
            )}
          </section>
        )}

        {!done && patient && (
          <section className="card">
            <h2>2. When</h2>
            <div className="row">
              <div><label>Doctor</label>
                <select value={doctorId} onChange={(e) => setDoctorId(e.target.value)}>
                  {doctors.map((d) => <option key={d.id} value={d.id}>{d.full_name}</option>)}
                </select></div>
              <div><label>Date</label><input type="date" value={day} onChange={(e) => setDay(e.target.value)} /></div>
              <div><label>Type</label>
                <select value={type} onChange={(e) => setType(e.target.value)}>
                  {(types.includes(type) ? types : [type, ...types]).map((t) => <option key={t}>{t}</option>)}
                </select></div>
              <div><label>Booked via</label>
                <select value={source} onChange={(e) => setSource(e.target.value)}>
                  <option value="phone_call">Phone call</option>
                  <option value="reception">At reception</option>
                </select></div>
            </div>
            {error && <p className="alert">{error}</p>}
            <h3>Open times</h3>
            {slots.length + urgent.length === 0 && <p className={closed ? "notice" : "muted"}>{closed ? `${closed} Pick another day or doctor.` : "No open times left on this day."}</p>}
            <div className="slots">
              {[...slots, ...urgent].sort().map((s) => (
                <button key={s} className={urgent.includes(s) ? "secondary urgent" : "secondary"} onClick={() => book(s, source)}>
                  {formatTime(s)}{urgent.includes(s) && " Urgent"}</button>
              ))}
            </div>
            <h3>Or</h3>
            <button onClick={() => book(new Date().toISOString(), "walk_in")}>
              Walk-in: add to the waiting room now
            </button>
          </section>
        )}
        {!done && !reschedule && me && (
          <WaitingList patient={patient} doctors={doctors} doctorId={doctorId} visitType={type} onBooked={setDone} />
        )}
      </main>
    </>
  );
}
