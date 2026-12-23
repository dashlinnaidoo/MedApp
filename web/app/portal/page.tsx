"use client";

import { useCallback, useEffect, useState } from "react";
import Documents, { CardScan } from "../Documents";
import Pill from "../Pill";
import Choice from "../Choice";
import PrepSteps from "../PrepSteps";
import { ComingUp, MyWaitlist, aboutType, useVisitTypes } from "../PortalBookings";
import { JoinWaitlist } from "../WaitingList";
import { Arrive, ArriveWithCode, MyPlace } from "./Arrive";
import PortalMessages, { useUnreadMessages } from "./Conversations";
import VisitCheckout from "./Checkout";
import Repeats from "./Repeats";
import {
  API_URL, ApiError, FLAG_TEXT, PRACTICE_ID, TIME_ZONE, api, apiBlob, formatDate, formatTime, formatWhen, rands, rangeText,
  type Appointment, type Invoice, type Patient, type PortalMessage, type PortalResult, type PortalVisit, type Practitioner,
} from "@/lib/api";
import type { BookAgain } from "@/lib/afterVisit";
import type { MyConversationDetail } from "@/lib/messages";
import { DEPENDANT_CODES, MEDICAL_AID_PLANS, MEDICAL_AID_SCHEMES } from "@/lib/options";

// What patients can pick as the reason for a visit. Reception sees it on the day sheet.
const PATIENT_VISIT_TYPES = ["General consultation", "Follow-up", "Sick child", "Chronic medication repeat",
  "Sick note", "Results discussion", "Vaccination"];

/** Patient web portal: the same features as the phone app, for patients who
 *  don't want to install it or who use a family member's computer. */
const KEY = "mediflow.patientToken";
const UPCOMING = ["booked", "confirmed", "checked_in", "with_nurse", "ready_for_doctor", "with_doctor"];

/** What the patient should do now, on the day of the visit. */
function todayMessage(a: Appointment): string | null {
  switch (a.status) {
    case "checked_in": return "You're checked in. Please take a seat; we'll send you a message when the nurse is ready.";
    case "with_nurse": return `It's your turn: please go to ${a.called_room ?? "the nurse"}${a.called_by_name ? ` (${a.called_by_name})` : ""}.`;
    case "ready_for_doctor": return "Thank you. Please wait in the waiting room; the doctor will call you next.";
    case "with_doctor": return `The doctor is ready for you: please go to ${a.called_room ?? "the consulting room"}.`;
    default: return null;
  }
}

function dayKey(d: Date) {
  return d.toLocaleDateString("en-CA", { timeZone: TIME_ZONE }); // YYYY-MM-DD
}

export default function Portal() {
  const [token, setTok] = useState<string | null>(null);
  const [tab, setTab] = useState<"home" | "book" | "messages" | "results" | "documents" | "details" | "visit" | "repeats">("home");
  const [visitId, setVisitId] = useState("");
  const [prefill, setPrefill] = useState<BookAgain | null>(null);
  const [asked, setAsked] = useState<MyConversationDetail | null>(null);
  const openVisit = (id: string) => { setVisitId(id); setTab("visit"); };
  const book = (b: BookAgain | null) => { setPrefill(b); setTab("book"); };

  const unread = useUnreadMessages(token, tab);

  const [practice, setPractice] = useState("Your practice");
  useEffect(() => {
    if (token) api<{ name: string }>("/portal/practice", {}, token).then((p) => setPractice(p.name)).catch(() => {});
  }, [token]);

  // The code on the poster at reception. It stays while the patient signs in, and is used once.
  const [arriving, setArriving] = useState("");
  const [arrivals, setArrivals] = useState(0);
  useEffect(() => {
    setTok(sessionStorage.getItem(KEY));
    const code = new URLSearchParams(window.location.search).get("checkin");
    if (code) { setArriving(code); window.history.replaceState(null, "", window.location.pathname); }
  }, []);
  const signOut = useCallback(() => { sessionStorage.removeItem(KEY); setTok(null); }, []);
  const arrived = useCallback(() => setArrivals((n) => n + 1), []);

  /** The follow-up of a visit, or a visit they missed: the form is filled in as far as we know. */
  const bookAgain = useCallback((query: string) => {
    api<BookAgain>(`/portal/book-again?${query}`, {}, token).catch(() => null).then((b) => { setPrefill(b); setTab("book"); });
  }, [token]);
  // Links in messages: ?visit=, ?followup= and ?rebook=. They wait until the patient has signed in.
  useEffect(() => {
    if (!token) return;
    const q = new URLSearchParams(window.location.search);
    const id = (k: string) => encodeURIComponent(q.get(k) ?? "");
    if (q.get("visit")) { setVisitId(q.get("visit")!); setTab("visit"); }
    else if (q.get("followup")) bookAgain(`visit=${id("followup")}`);
    else if (q.get("rebook")) bookAgain(`appointment=${id("rebook")}`);
    else return;
    window.history.replaceState(null, "", window.location.pathname);
  }, [token, bookAgain]);
  function openNotice({ data }: PortalMessage) {
    if (data.type === "visit_summary" && data.consultation_id) openVisit(data.consultation_id);
    else if (data.type === "follow_up" && data.consultation_id) bookAgain(`visit=${data.consultation_id}`);
    else if (data.type === "missed_visit" && data.appointment_id) bookAgain(`appointment=${data.appointment_id}`);
    else setTab(MESSAGE_OPENS[data.type ?? ""].tab);
  }

  if (!token) return (<div className={arriving ? "arriving" : undefined}>
    {arriving && <ArriveWithCode />}
    <SignIn onToken={(t) => { sessionStorage.setItem(KEY, t); setTok(t); }} />
  </div>);

  return (
    <main style={{ maxWidth: 720 }}>
      <div className="page-head">
        <h1>{practice}</h1>
        <a href="#" onClick={(e) => { e.preventDefault(); signOut(); }}>Sign out</a>
      </div>
      <div className="chips" role="tablist" style={{ marginBottom: "1.25rem" }}>
        {([["home", "My visits"], ["book", "Book a visit"], ["messages", "Messages"], ["results", "My results"], ["repeats", "Repeat prescriptions"], ["documents", "My documents"], ["details", "My details"]] as const).map(([k, t]) => (
          <button key={k} role="tab" aria-pressed={tab === k} onClick={() => { setPrefill(null); setAsked(null); setTab(k); }}>{t}{k === "messages" && unread > 0 && ` (${unread} new)`}</button>
        ))}
      </div>
      {arriving && <Arrive code={arriving} token={token} onExpired={signOut} onChanged={arrived} onDone={() => setArriving("")} />}
      {tab === "home" && <Home key={arrivals} token={token} onExpired={signOut} onBook={() => book(null)} onOpenVisit={openVisit} />}
      {tab === "visit" && <VisitCheckout key={visitId} id={visitId} token={token} onBack={() => setTab("home")} onBook={book}
        onRepeats={() => setTab("repeats")} onAsked={(c) => { setAsked(c); setTab("messages"); }} />}
      {tab === "repeats" && <Repeats token={token} onOpenVisit={openVisit} onBook={() => book(null)} />}
      {tab === "book" && <Book token={token} start={prefill} onBooked={() => setTab("home")} />}
      {tab === "messages" && <PortalMessages token={token} start={asked} onOpen={setTab} notices={<Messages token={token} onOpen={openNotice} />} />}
      {tab === "results" && <MyResults token={token} />}
      {tab === "documents" && <MyDocuments token={token} />}
      {tab === "details" && <Details token={token} />}
    </main>
  );
}

/** Where tapping a message takes you, by what it is about. */
const MESSAGE_OPENS: Record<string, { tab: "home" | "results" | "repeats" | "book"; text: string }> = {
  results: { tab: "results", text: "See my results" },
  visit_summary: { tab: "home", text: "See my visit" },
  follow_up: { tab: "book", text: "Book the follow-up" },
  missed_visit: { tab: "book", text: "Choose another time" },
  account: { tab: "home", text: "See my account" },
  repeat: { tab: "repeats", text: "See my repeat prescriptions" },
  appointment: { tab: "home", text: "See my visits" },
  prepare: { tab: "home", text: "Get ready here" },
  waitlist: { tab: "home", text: "See the open time" },
};

function Messages({ token, onOpen }: { token: string; onOpen: (m: PortalMessage) => void }) {
  const [messages, setMessages] = useState<PortalMessage[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<PortalMessage[]>("/portal/notifications", {}, token).then(setMessages)
      .catch(() => setError("We couldn't load your notices. Check your internet connection and try again."));
  }, [token]);
  const many = new Set((messages ?? []).map((m) => m.patient_id)).size > 1;
  return (
    <section className="card">
      <h2>Notices from the practice</h2>
      {error && <p className="alert" role="alert">{error}</p>}
      {!messages && !error && <p className="muted">Loading…</p>}
      {messages?.length === 0 && <p className="muted">No notices yet. Reminders and news about your visits appear here.</p>}
      {messages?.map((m) => {
        const opens = MESSAGE_OPENS[m.data.type ?? ""];
        return (
          <div key={m.id} className="rx">
            <p style={{ margin: 0 }}><strong>{m.title}</strong>{many && ` · ${m.patient_name}`}</p>
            <p className="muted" style={{ margin: 0 }}>{formatWhen(m.created_at)}</p>
            <p style={{ margin: "0.4rem 0", overflowWrap: "anywhere" }}><WithLinks text={m.body} /></p>
            {opens && <button className="small secondary" onClick={() => onOpen(m)}>{opens.text}</button>}
          </div>
        );
      })}
    </section>
  );
}

/** Links in messages, shown as words instead of a long address. */
function WithLinks({ text }: { text: string }) {
  return <>{text.split(/(https?:\/\/\S+)/).map((part, i) => (
    i % 2 ? <a key={i} href={part}>{part.includes("/prepare/") ? "get ready here" : part.includes("/portal?") ? "open the booking page" : "calendar link"}</a> : part))}</>;
}

function SignIn({ onToken }: { onToken: (t: string) => void }) {
  const [mobile, setMobile] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [devCode, setDevCode] = useState<string | null>(null);
  const [error, setError] = useState("");

  async function requestCode(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const r = await api<{ dev_code?: string | null }>("/portal/login/request-code", {
        method: "POST", body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile }),
      }, null);
      setDevCode(r.dev_code ?? null);
      setSent(true);
    } catch (err) { setError((err as Error).message); }
  }

  async function verify(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const { access_token } = await api<{ access_token: string }>("/portal/login/verify", {
        method: "POST", body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile, code }),
      }, null);
      onToken(access_token);
    } catch (err) { setError((err as Error).message); }
  }

  return (
    <div className="auth">
      <aside>
        <div style={{ fontWeight: 700, fontSize: "1.2rem" }}>MediFlow</div>
        <div>
          <h1>See the doctor without the phone queue.</h1>
          <p>Book and cancel visits for you and your children, see your account, and get a check-in code
            for the front desk.</p>
        </div>
        <p style={{ fontSize: "0.95rem" }}>No cellphone? Phone or visit the practice and reception will book for you.</p>
      </aside>
      <section>
        {!sent ? (
          <form onSubmit={requestCode}>
            <h2 style={{ fontSize: "1.6rem" }}>Patient sign-in</h2>
            <label htmlFor="m">Your cellphone number</label>
            <input id="m" type="tel" autoComplete="tel" placeholder="082 000 0001" value={mobile}
              onChange={(e) => setMobile(e.target.value)} required />
            <p className="muted">We&apos;ll send you a 6-digit code. No password to remember.</p>
            {error && <p className="error">{error}</p>}
            <p><button type="submit" style={{ width: "100%" }}>Send me a code</button></p>
          </form>
        ) : (
          <form onSubmit={verify}>
            <h2 style={{ fontSize: "1.6rem" }}>Enter your code</h2>
            {devCode && <p className="notice">Demo mode, so no SMS was sent. Your code is <strong>{devCode}</strong>.</p>}
            <label htmlFor="c">6-digit code</label>
            <input id="c" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code}
              onChange={(e) => setCode(e.target.value)} required />
            {error && <p className="error">{error}</p>}
            <p><button type="submit" style={{ width: "100%" }}>Sign in</button></p>
            <p className="row" style={{ justifyContent: "space-between" }}>
              <a href="#" style={{ flex: "0 0 auto" }} onClick={(e) => { e.preventDefault(); setCode(""); requestCode(e); }}>Send a new code</a>
              <a href="#" style={{ flex: "0 0 auto" }} onClick={(e) => { e.preventDefault(); setSent(false); setCode(""); }}>Use a different number</a>
            </p>
          </form>
        )}
      </section>
    </div>
  );
}

function Home({ token, onExpired, onBook, onOpenVisit }: { token: string; onExpired: () => void; onBook: () => void; onOpenVisit: (id: string) => void }) {
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [visits, setVisits] = useState<PortalVisit[]>([]);
  const [statement, setStatement] = useState<{ invoices: Invoice[]; balance_cents: number; awaiting_medical_aid_cents: number; to_send_medical_aid_cents: number } | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setAppts(await api<Appointment[]>("/portal/appointments", {}, token));
      setStatement(await api("/portal/statement", {}, token));
      setVisits(await api<PortalVisit[]>("/portal/visits", {}, token));
    } catch (e) {
      // Only a rejected sign-in signs you out. A dropped connection just shows a message.
      if (e instanceof ApiError && e.status === 401) onExpired();
      else setError("We couldn't load your visits. Check your internet connection and try again.");
    }
  }, [token, onExpired]);
  useEffect(() => { load(); }, [load]);

  const [preparing, setPreparing] = useState<string | null>(null);

  const today = dayKey(new Date());
  const upcoming = appts.filter((a) => UPCOMING.includes(a.status) && dayKey(new Date(a.starts_at)) >= today);
  const next = upcoming[0];
  const past = appts.filter((a) => !upcoming.includes(a)).reverse().slice(0, 6);
  const isToday = !!next && dayKey(new Date(next.starts_at)) === today;
  const inProgress = isToday && ["checked_in", "with_nurse", "ready_for_doctor", "with_doctor"].includes(next.status);

  // On the day, keep checking so "it's your turn" shows up without refreshing.
  useEffect(() => {
    if (!inProgress) return;
    const t = setInterval(load, 15_000);
    return () => clearInterval(t);
  }, [inProgress, load]);

  async function checkIn(id: string) {
    setError("");
    try { await api(`/portal/appointments/${id}/check-in`, { method: "POST" }, token); load(); }
    catch (err) { setError((err as Error).message); }
  }

  if (preparing) return (
    <>
      <p><button className="secondary small" onClick={() => { setPreparing(null); load(); }}>Back to my visits</button></p>
      <PrepSteps base={`/portal/appointments/${preparing}/prep`} token={token} onExpired={onExpired} />
    </>
  );

  return (
    <>
      {next ? (
        <div className="ticket">
          <p>Next visit: {next.patient_name}</p>
          <p><strong>{formatDate(next.starts_at)} at {formatTime(next.starts_at)}</strong> · {next.consultation_type}</p>
          {isToday && todayMessage(next) ? (
            <p style={{ fontSize: "1.3rem" }} role="status"><strong>{todayMessage(next)}</strong></p>
          ) : (<>
            <div className="code" aria-label="Check-in code">{next.reference}</div>
            <p>{isToday ? "When you arrive, scan the check-in poster, press I'm here, or show this code at reception." : "Show this code or type it at the check-in kiosk when you arrive."}</p>
          </>)}
          {inProgress && next.status !== "with_doctor" && <MyPlace appointmentId={next.id} status={next.status} token={token} />}
          <p className="row" style={{ gap: "0.5rem" }}>
            {isToday && ["booked", "confirmed"].includes(next.status) && (
              <button className="secondary" style={{ flex: "0 0 auto" }} onClick={() => checkIn(next.id)}>I&apos;m here: check me in</button>
            )}
            {!isToday && next.calendar_path && (
              <a href={`${API_URL}${next.calendar_path}`} style={{ color: "#fff", flex: "0 0 auto" }}>Add to my calendar</a>
            )}
          </p>
        </div>
      ) : (
        <div className="card"><p>You have no upcoming visits.</p><button onClick={onBook}>Book a visit</button></div>
      )}
      {error && <p className="alert">{error}</p>}
      <MyWaitlist token={token} onBooked={load} />
      {upcoming.length > 0 && <ComingUp visits={upcoming} token={token} onChanged={load} onPrepare={(a) => setPreparing(a.id)} />}
      <section className="card">
        <h2>My account</h2>
        <p style={{ fontSize: "1.4rem", margin: 0 }}><strong>{rands(statement?.balance_cents ?? 0)}</strong></p>
        <p className="muted">{(statement?.balance_cents ?? 0) > 0
          ? "Still to pay. Pay at reception by card, cash or EFT."
          : "Nothing to pay now. Thank you."}</p>
        {(statement?.awaiting_medical_aid_cents ?? 0) > 0 && (
          <p>{rands(statement!.awaiting_medical_aid_cents)} has been sent to your medical aid. You only pay what
            they don&apos;t cover.</p>
        )}
        {(statement?.to_send_medical_aid_cents ?? 0) > 0 && (
          <p>{rands(statement!.to_send_medical_aid_cents)} is to be sent to your medical aid. You don&apos;t have to pay this part now.</p>
        )}
        {statement && statement.invoices.length > 0 && (
          <table><thead><tr><th>Invoice</th><th>Date</th><th>Total</th><th>Still to pay</th></tr></thead><tbody>
            {statement.invoices.map((i) => (
              <tr key={i.id}><td>{i.number}
                {i.payments.map((p) => <div key={p.id}><a href={`/receipt/${p.id}?mine`}>{p.method === "credit_note" ? "Credit note" : "Receipt"} {rands(p.amount_cents)}</a></div>)}</td>
                <td>{formatDate(i.created_at)}</td>
                <td>{rands(i.total_cents)}</td><td>{i.awaiting_medical_aid_cents > 0 && <div className="muted">With medical aid</div>}
                  {i.to_send_medical_aid_cents > 0 && <div className="muted">To be sent to medical aid</div>}
                  {rands(i.balance_cents - i.awaiting_medical_aid_cents - i.to_send_medical_aid_cents)}</td></tr>
            ))}
          </tbody></table>
        )}
      </section>
      {visits.length > 0 && (
        <section className="card">
          <h2>Visit summaries</h2>
          {visits.slice(0, 5).map((v) => (
            <div key={v.id} className="rx">
              <p style={{ margin: 0 }}><strong>{formatDate(v.seen_on)}</strong> · {v.patient_name} · {v.doctor_name}</p>
              <p style={{ whiteSpace: "pre-wrap", margin: "0.4rem 0" }}>{v.summary}</p>
              <button className="small secondary" aria-label={`Open the visit of ${formatDate(v.seen_on)}`} onClick={() => onOpenVisit(v.id)}>Documents and what to pay</button>
            </div>
          ))}
        </section>
      )}
      {past.length > 0 && (
        <section className="card">
          <h2>Earlier visits</h2>
          <table><tbody>
            {past.map((a) => (
              <tr key={a.id} className={`stripe s-${a.status}`}>
                <td>{formatDate(a.starts_at)}</td><td>{a.patient_name}</td><td><Pill s={a.status} /></td>
              </tr>
            ))}
          </tbody></table>
        </section>
      )}
    </>
  );
}

function Book({ token, onBooked, start = null }: { token: string; onBooked: () => void; start?: BookAgain | null }) {
  const [me, setMe] = useState<Patient | null>(null);
  const [family, setFamily] = useState<Patient[]>([]);
  const [forId, setForId] = useState("");
  const [doctors, setDoctors] = useState<Practitioner[]>([]);
  const [doctorId, setDoctorId] = useState("");
  // Three weeks from today, or around the day the doctor asked for.
  const wanted = start?.day && start.day > dayKey(new Date()) ? start.day : null;
  const skip = wanted ? Math.max(0, Math.round((Date.parse(wanted) - Date.parse(dayKey(new Date()))) / 86400000) - 7) : 0;
  const days = Array.from({ length: 21 }, (_, i) => dayKey(new Date(Date.now() + (skip + i) * 86400000)));
  const [day, setDay] = useState(wanted ?? days[1]);
  const [slots, setSlots] = useState<string[] | null>(null);
  const [closed, setClosed] = useState("");
  const types = useVisitTypes(token, PATIENT_VISIT_TYPES);
  const [chosen, setVisitType] = useState(start?.visit_type ?? "");
  const type = types.find((t) => t.name === chosen) ?? types[0];
  const visitType = type.name;
  const [tries, setTries] = useState(0);
  const [picked, setPicked] = useState<string | null>(null);
  const [booked, setBooked] = useState<Appointment | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Patient>("/portal/me", {}, token).then((p) => { setMe(p); setForId(start?.patient_id ?? p.id); });
    api<Patient[]>("/portal/me/family", {}, token).then(setFamily);
    api<Practitioner[]>("/portal/practitioners", {}, token).then((d) => {
      setDoctors(d); setDoctorId((d.find((x) => x.id === start?.practitioner_id) ?? d[0])?.id ?? "");
    });
  }, [token, start]);

  useEffect(() => {
    if (!doctorId) return;
    setSlots(null); setPicked(null);
    let current = true;
    api<string[]>(`/portal/availability?practitioner_id=${doctorId}&day=${day}&visit_type=${encodeURIComponent(visitType)}`, {}, token)
      .then((r) => { if (current) setSlots(r); }).catch(() => { if (current) setSlots([]); });
    setClosed("");
    api<{ reason: string | null }>(`/portal/availability/closed?practitioner_id=${doctorId}&day=${day}`, {}, token)
      .then((r) => { if (current) setClosed(r.reason ?? ""); }).catch(() => {});
    return () => { current = false; };
  }, [token, doctorId, day, visitType, tries]);

  async function book(slot: string) {
    setError("");
    try {
      setBooked(await api<Appointment>("/portal/appointments?source=patient_web", {
        method: "POST", body: JSON.stringify({ starts_at: slot, practitioner_id: doctorId, for_patient_id: forId,
          consultation_type: visitType }),
      }, token));
      setPicked(null);
    } catch (err) { setError((err as Error).message); setPicked(null); setTries((n) => n + 1); }
  }

  const people = me ? [me, ...family] : family;
  const who = people.find((p) => p.id === forId);
  const doctor = doctors.find((d) => d.id === doctorId);

  if (booked) return (
    <>
      <div className="ticket">
        <p>Booked for {booked.patient_name}{doctor ? ` with ${doctor.full_name}` : ""}</p>
        <p><strong>{formatDate(booked.starts_at)} at {formatTime(booked.starts_at)}</strong> · {booked.consultation_type}</p>
        <div className="code" aria-label="Check-in code">{booked.reference}</div>
        <p>Show this code or type it at the check-in kiosk when you arrive.</p>
      </div>
      <p className="row"><button onClick={onBooked}>Done</button>
        <button className="secondary" onClick={() => setBooked(null)}>Book another visit</button></p>
    </>
  );
  const dayLabel = (d: string) => new Date(`${d}T12:00:00`).toLocaleDateString("en-ZA", { weekday: "short", day: "numeric", month: "short" });

  return (
    <section className="card">
      <h2>Who is the visit for?</h2>
      <div className="chips">
        {people.map((p) => (
          <button key={p.id} aria-pressed={forId === p.id} onClick={() => setForId(p.id)}>
            {p.id === me?.id ? "Me" : p.first_name}
          </button>
        ))}
      </div>
      <h3>What is the visit for?</h3>
      <select aria-label="What is the visit for?" value={visitType} onChange={(e) => setVisitType(e.target.value)}>
        {types.map((t) => <option key={t.name}>{t.name}</option>)}
      </select>
      {aboutType(type) && <p className="muted" style={{ margin: "0.4rem 0 0" }}>{aboutType(type)}</p>}
      <h3>Doctor</h3>
      <div className="chips">
        {doctors.map((d) => (
          <button key={d.id} aria-pressed={doctorId === d.id} onClick={() => setDoctorId(d.id)}>{d.full_name}</button>
        ))}
      </div>
      <h3>Day</h3>
      <div className="chips">
        {days.map((d) => <button key={d} aria-pressed={day === d} onClick={() => setDay(d)}>{dayLabel(d)}</button>)}
      </div>
      <h3>Time</h3>
      {slots === null && <p className="muted">Checking open times…</p>}
      {slots?.length === 0 && <p className={closed ? "notice" : "muted"}>{closed || "No open times left on this day."} Try another day or doctor.</p>}
      <div className="slots">
        {slots?.map((s) => <button key={s} className={picked === s ? "" : "secondary"} onClick={() => setPicked(s)}>{formatTime(s)}</button>)}
      </div>
      {picked && (
        <div className="notice" style={{ marginTop: "1rem" }}>
          <p style={{ marginTop: 0 }}>Book <strong>{who?.id === me?.id ? "yourself" : who?.first_name}</strong>
            {doctor ? <> with <strong>{doctor.full_name}</strong></> : null} on{" "}
            <strong>{dayLabel(day)} at {formatTime(picked)}</strong> for {visitType.toLowerCase()}?</p>
          <span className="row" style={{ gap: "0.5rem" }}>
            <button style={{ flex: "0 0 auto" }} onClick={() => book(picked)}>Yes, book it</button>
            <button className="secondary" style={{ flex: "0 0 auto" }} onClick={() => setPicked(null)}>Choose another time</button>
          </span>
        </div>
      )}
      {error && <p className="error">{error}</p>}
      <details style={{ marginTop: "1.25rem" }}>
        <summary>No time that suits you? Join the waiting list</summary>
        <p className="muted">We message you when an earlier time opens up. You have 30 minutes to take it.</p>
        <JoinWaitlist path="/portal/waitlist" token={token} who={{ for_patient_id: forId }} doctors={doctors} doctorId={doctorId} visitType={visitType} />
      </details>
    </section>
  );
}

const FIELDS: [keyof Patient, string, string?][] = [
  ["mobile_number", "Cellphone number", "tel"],
  ["email", "Email", "email"],
  ["contact_channel", "How should we contact you?"],
  ["medical_aid_scheme", "Medical aid"],
  ["medical_aid_plan", "Plan"],
  ["medical_aid_number", "Membership number"],
  ["dependant_code", "Dependant code (on your card)"],
];

const CONTACT = [
  { value: "sms", label: "SMS" }, { value: "whatsapp", label: "WhatsApp" }, { value: "email", label: "Email" },
  { value: "app", label: "The MediFlow app" },
];

function Details({ token }: { token: string }) {
  const [p, setP] = useState<Patient | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api<Patient>("/portal/me", {}, token).then((me) => {
      setP(me);
      setForm(Object.fromEntries(FIELDS.map(([k]) => [k, (me[k] as string | null) ?? ""])));
    });
  }, [token]);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setMsg(""); setError("");
    const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v.trim() || null]));
    try {
      setP(await api<Patient>("/portal/me", { method: "PATCH", body: JSON.stringify(body) }, token));
      setMsg("Saved. Reception will see your new details straight away.");
    } catch (err) { setError((err as Error).message); }
  }

  if (!p) return <p className="muted">Loading…</p>;
  return (
    <form className="card" onSubmit={save}>
      <h2>{p.first_name} {p.last_name}</h2>
      <p className="muted">Born {formatDate(p.date_of_birth)}. To change your name or date of birth, please ask reception.</p>
      {p.allergies.length > 0 && <p className="alert"><strong>Allergies on file:</strong> {p.allergies.join(", ")}</p>}
      {FIELDS.map(([k, l, type]) => {
        const put = (v: string) => setForm({ ...form, [k]: v });
        const noAid = !form.medical_aid_scheme;
        return (
          <div key={k}>
            {k === "medical_aid_scheme" && (
              <CardScan path="/portal/medical-aid-card" token={token} onRead={(d) => setForm((f) => ({
                ...f,
                medical_aid_scheme: d.medical_aid_scheme ?? f.medical_aid_scheme ?? "",
                medical_aid_plan: d.medical_aid_plan ?? f.medical_aid_plan ?? "",
                medical_aid_number: d.medical_aid_number ?? f.medical_aid_number ?? "",
                dependant_code: d.dependant_code ?? f.dependant_code ?? "",
              }))} />
            )}
            <label htmlFor={k}>{l}</label>
            {k === "medical_aid_scheme" ? (
              <Choice id={k} value={form[k] ?? ""} onChange={put} options={MEDICAL_AID_SCHEMES} placeholder="None (I pay cash)" />
            ) : k === "medical_aid_plan" ? (<>
              <input id={k} list="my-plans" disabled={noAid} value={form[k] ?? ""} onChange={(e) => put(e.target.value)}
                placeholder={noAid ? "" : "Pick or type your plan"} />
              <datalist id="my-plans">{(MEDICAL_AID_PLANS[form.medical_aid_scheme ?? ""] ?? []).map((x) => <option key={x} value={x} />)}</datalist>
            </>) : k === "dependant_code" ? (
              <select id={k} disabled={noAid} value={form[k] ?? ""} onChange={(e) => put(e.target.value)}>
                <option value="">Not sure</option>
                {DEPENDANT_CODES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
              </select>
            ) : k === "contact_channel" ? (
              <select id={k} value={form[k] ?? "sms"} onChange={(e) => put(e.target.value)}>
                {CONTACT.some((c) => c.value === form[k]) ? null : <option value={form[k]}>Keep as it is</option>}
                {CONTACT.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
              </select>
            ) : k === "medical_aid_number" ? (
              <input id={k} disabled={noAid} value={form[k] ?? ""} onChange={(e) => put(e.target.value)} />
            ) : (
              <input id={k} type={type ?? "text"} value={form[k] ?? ""} onChange={(e) => put(e.target.value)} />
            )}
          </div>
        );
      })}
      {error && <p className="error">{error}</p>}
      {msg && <p className="ok">{msg}</p>}
      <p><button type="submit">Save my details</button></p>
    </form>
  );
}

function MyDocuments({ token }: { token: string }) {
  const [people, setPeople] = useState<Patient[] | null>(null);
  useEffect(() => {
    Promise.all([api<Patient>("/portal/me", {}, token), api<Patient[]>("/portal/me/family", {}, token)])
      .then(([me, fam]) => setPeople([me, ...fam])).catch(() => setPeople([]));
  }, [token]);
  if (!people) return <p className="muted">Loading…</p>;
  return (
    <>
      <p className="muted">Scan prescriptions and sick notes (your medical aid card is under My details), or download a copy of a sick
        note for your employer. Only you and the practice can see these.</p>
      <Documents token={token} people={people} title="My documents" paths={{
        list: "/portal/documents", upload: "/portal/documents",
        file: (d) => `/portal/documents/${d}/file`, remove: (d) => `/portal/documents/${d}/remove`,
      }} />
    </>
  );
}


/** Blood and radiology results the doctor has shared, with the doctor's message in plain words. */
function MyResults({ token }: { token: string }) {
  const [results, setResults] = useState<PortalResult[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<PortalResult[]>("/portal/results", {}, token).then(setResults).catch((e) => setError(e.message));
  }, [token]);

  async function open(id: string) {
    try {
      const b = await apiBlob(`/portal/results/${id}/file`, token);
      window.open(URL.createObjectURL(b), "_blank", "noopener");
    } catch (e) { setError((e as Error).message); }
  }

  if (error) return <p className="alert">{error}</p>;
  if (!results) return <p className="muted">Loading…</p>;
  const many = new Set(results.map((r) => r.patient_id)).size > 1;
  return (
    <>
      <p className="muted">Your doctor looks at every result first and adds a note before it shows here. If anything
        worries you, phone the practice.</p>
      {results.length === 0 && <div className="card"><p className="muted" style={{ margin: 0 }}>No results yet.</p></div>}
      {results.map((r) => (
        <section key={r.id} className={`card result f-${r.patient_flag === "normal" ? "normal" : r.patient_flag === "see_doctor" ? "urgent" : "abnormal"}`}>
          <h2 style={{ marginBottom: "0.25rem" }}>{r.title}{many ? `, ${r.patient_name.split(" ")[0]}` : ""}</h2>
          <p className="muted">{formatDate(r.taken_on)}{r.provider ? `, ${r.provider}` : ""}</p>
          <p><strong>{r.patient_flag_label}</strong></p>
          {r.patient_note && <p>Your doctor says: “{r.patient_note}”</p>}
          {r.kind === "lab" ? (
            <table className="lab"><thead><tr><th>Test</th><th>Your result</th><th>Normal range</th></tr></thead><tbody>
              {r.values.map((v, i) => (
                <tr key={i}><td>{v.name}</td>
                  <td className={v.flag ? "flag-bad" : ""}><strong>{v.value}</strong> {v.unit}
                    {v.flag && <span className="flag">{FLAG_TEXT[v.flag]}</span>}</td>
                  <td className="muted">{rangeText(v.low, v.high)}</td></tr>
              ))}
            </tbody></table>
          ) : (
            r.impression && <p><strong>Summary from the radiologist:</strong> {r.impression}</p>
          )}
          {r.has_file && <p><button className="secondary small" onClick={() => open(r.id)}>Open or download the report</button></p>}
          {r.patient_flag === "see_doctor" && <p className="muted">Book a visit from the “Book a visit” tab and choose “Results discussion”.</p>}
        </section>
      ))}
    </>
  );
}
