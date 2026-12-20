"use client";

import { useCallback, useEffect, useState } from "react";
import Documents from "../Documents";
import Pill from "../Pill";
import {
  PRACTICE_ID, TIME_ZONE, api, formatDate, formatTime, rands,
  type Appointment, type Invoice, type Patient, type Practitioner,
} from "@/lib/api";

/** Patient web portal: the same features as the phone app, for patients who
 *  don't want to install it or who use a family member's computer. */
const KEY = "mediflow.patientToken";
const UPCOMING = ["booked", "confirmed", "checked_in", "with_nurse", "with_doctor"];

function dayKey(d: Date) {
  return d.toLocaleDateString("en-CA", { timeZone: TIME_ZONE }); // YYYY-MM-DD
}

export default function Portal() {
  const [token, setTok] = useState<string | null>(null);
  const [tab, setTab] = useState<"home" | "book" | "documents" | "details">("home");

  useEffect(() => { setTok(sessionStorage.getItem(KEY)); }, []);
  const signOut = () => { sessionStorage.removeItem(KEY); setTok(null); };

  if (!token) return <SignIn onToken={(t) => { sessionStorage.setItem(KEY, t); setTok(t); }} />;

  return (
    <main style={{ maxWidth: 720 }}>
      <div className="page-head">
        <h1>Jacaranda Family Practice</h1>
        <a href="#" onClick={(e) => { e.preventDefault(); signOut(); }}>Sign out</a>
      </div>
      <div className="chips" role="tablist" style={{ marginBottom: "1.25rem" }}>
        {([["home", "My visits"], ["book", "Book a visit"], ["documents", "My documents"], ["details", "My details"]] as const).map(([k, t]) => (
          <button key={k} role="tab" aria-pressed={tab === k} onClick={() => setTab(k)}>{t}</button>
        ))}
      </div>
      {tab === "home" && <Home token={token} onExpired={signOut} onBook={() => setTab("book")} />}
      {tab === "book" && <Book token={token} onBooked={() => setTab("home")} />}
      {tab === "documents" && <MyDocuments token={token} />}
      {tab === "details" && <Details token={token} />}
    </main>
  );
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
            <p><a href="#" onClick={(e) => { e.preventDefault(); setSent(false); setCode(""); }}>Use a different number</a></p>
          </form>
        )}
      </section>
    </div>
  );
}

function Home({ token, onExpired, onBook }: { token: string; onExpired: () => void; onBook: () => void }) {
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [statement, setStatement] = useState<{ invoices: Invoice[]; balance_cents: number } | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setAppts(await api<Appointment[]>("/portal/appointments", {}, token));
      setStatement(await api("/portal/statement", {}, token));
    } catch { onExpired(); }
  }, [token, onExpired]);
  useEffect(() => { load(); }, [load]);

  async function cancel(id: string) {
    setError("");
    try { await api(`/portal/appointments/${id}/cancel`, { method: "POST" }, token); load(); }
    catch (err) { setError((err as Error).message); }
  }

  const today = dayKey(new Date());
  const upcoming = appts.filter((a) => UPCOMING.includes(a.status) && dayKey(new Date(a.starts_at)) >= today);
  const next = upcoming[0];
  const past = appts.filter((a) => !upcoming.includes(a)).reverse().slice(0, 6);

  return (
    <>
      {next ? (
        <div className="ticket">
          <p>Next visit: {next.patient_name}</p>
          <p><strong>{formatDate(next.starts_at)} at {formatTime(next.starts_at)}</strong></p>
          <div className="code" aria-label="Check-in code">{next.reference}</div>
          <p>Show this code or type it at the check-in kiosk when you arrive.</p>
        </div>
      ) : (
        <div className="card"><p>You have no upcoming visits.</p><button onClick={onBook}>Book a visit</button></div>
      )}
      {error && <p className="alert">{error}</p>}
      {upcoming.length > 0 && (
        <section className="card">
          <h2>Coming up</h2>
          <table><tbody>
            {upcoming.map((a) => (
              <tr key={a.id} className={`stripe s-${a.status}`}>
                <td>{formatDate(a.starts_at)} at {formatTime(a.starts_at)}</td>
                <td>{a.patient_name}</td>
                <td><Pill s={a.status} /></td>
                <td style={{ textAlign: "right" }}>{(a.status === "booked" || a.status === "confirmed") &&
                  <button className="small secondary" onClick={() => cancel(a.id)}>Cancel</button>}</td>
              </tr>
            ))}
          </tbody></table>
        </section>
      )}
      <section className="card">
        <h2>My account</h2>
        <p style={{ fontSize: "1.4rem", margin: 0 }}><strong>{rands(statement?.balance_cents ?? 0)}</strong></p>
        <p className="muted">{(statement?.balance_cents ?? 0) > 0
          ? "Still to pay. Pay at reception by card, cash or EFT."
          : "Nothing owing. Thank you."}</p>
        {statement && statement.invoices.length > 0 && (
          <table><thead><tr><th>Invoice</th><th>Date</th><th>Total</th><th>Still to pay</th></tr></thead><tbody>
            {statement.invoices.map((i) => (
              <tr key={i.id}><td>{i.number}</td><td>{formatDate(i.created_at)}</td>
                <td>{rands(i.total_cents)}</td><td>{rands(i.balance_cents)}</td></tr>
            ))}
          </tbody></table>
        )}
      </section>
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

function Book({ token, onBooked }: { token: string; onBooked: () => void }) {
  const [me, setMe] = useState<Patient | null>(null);
  const [family, setFamily] = useState<Patient[]>([]);
  const [forId, setForId] = useState("");
  const [doctors, setDoctors] = useState<Practitioner[]>([]);
  const [doctorId, setDoctorId] = useState("");
  const days = Array.from({ length: 21 }, (_, i) => dayKey(new Date(Date.now() + i * 86400000)));
  const [day, setDay] = useState(days[1]);
  const [slots, setSlots] = useState<string[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Patient>("/portal/me", {}, token).then((p) => { setMe(p); setForId(p.id); });
    api<Patient[]>("/portal/me/family", {}, token).then(setFamily);
    api<Practitioner[]>("/portal/practitioners", {}, token).then((d) => { setDoctors(d); if (d[0]) setDoctorId(d[0].id); });
  }, [token]);

  useEffect(() => {
    if (!doctorId) return;
    setSlots(null);
    api<string[]>(`/portal/availability?practitioner_id=${doctorId}&day=${day}`, {}, token)
      .then(setSlots).catch(() => setSlots([]));
  }, [token, doctorId, day]);

  async function book(slot: string) {
    setError("");
    try {
      await api("/portal/appointments?source=patient_web", {
        method: "POST", body: JSON.stringify({ starts_at: slot, practitioner_id: doctorId, for_patient_id: forId }),
      }, token);
      onBooked();
    } catch (err) { setError((err as Error).message); }
  }

  const people = me ? [me, ...family] : family;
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
      {slots?.length === 0 && <p className="muted">No open times on this day. Try another day or doctor.</p>}
      <div className="slots">
        {slots?.map((s) => <button key={s} className="secondary" onClick={() => book(s)}>{formatTime(s)}</button>)}
      </div>
      {error && <p className="error">{error}</p>}
    </section>
  );
}

const FIELDS: [keyof Patient, string, string?][] = [
  ["mobile_number", "Cellphone number", "tel"],
  ["email", "Email", "email"],
  ["medical_aid_scheme", "Medical aid"],
  ["medical_aid_plan", "Plan"],
  ["medical_aid_number", "Membership number"],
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
      {FIELDS.map(([k, l, type]) => (
        <div key={k}>
          <label htmlFor={k}>{l}</label>
          <input id={k} type={type ?? "text"} value={form[k] ?? ""} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
        </div>
      ))}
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
      <p className="muted">Scan your medical aid card, prescriptions and sick notes, or download a copy of a sick
        note for your employer. Only you and the practice can see these.</p>
      <Documents token={token} people={people} title="My documents" paths={{
        list: "/portal/documents", upload: "/portal/documents",
        file: (d) => `/portal/documents/${d}/file`, remove: (d) => `/portal/documents/${d}/remove`,
      }} />
    </>
  );
}
