import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, Linking, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import {
  API_URL, FLAG_TEXT, TIME_ZONE, api, rangeText, type Appointment, type Patient, type PatientResult, type Visit,
} from "../api";
import { onConversationTapped, onNoticeTapped, showNotification, type NoticeData } from "../notifications";
import { CardScanButton, DocCard, KIND, KINDS, ScanForm, uploadDoc, type Doc, type DocKind } from "../documents";
import { DEPENDANT_CODES, MEDICAL_AID_SCHEMES, PATIENT_VISIT_TYPES } from "../options";
import { Button, Field, Header, Pick, Section, c, s } from "../ui";
import { aboutType } from "../beforeVisit";
import type { BookAgain } from "../afterVisit";
import { JoinWaitlist, MoveVisit, MyWaitlist, UpcomingVisits, useVisitTypes } from "./BeforeVisit";
import VisitCheckout from "./Checkout";
import { useUnreadMessages } from "./Conversations";
import Messages from "./Messages";
import MyPlace from "./MyPlace";
import Prepare from "./Prepare";
import Repeats from "./Repeats";

type Me = Patient & { mobile_number: string | null; email: string | null; contact_channel: string;
  medical_aid_plan: string | null; dependant_code: string | null };
type Practitioner = { id: string; full_name: string };
type View_ = "home" | "book" | "details" | "details-scan" | "documents" | "results" | "visits" | "messages"
  | "prepare" | "move" | "visit" | "repeats";

const IN_PROGRESS = ["checked_in", "with_nurse", "ready_for_doctor", "with_doctor"];
const dayOf = (iso: string | Date) => new Date(iso).toLocaleDateString("en-CA", { timeZone: TIME_ZONE });

/** What to do now, on the day of the visit. */
function nowMessage(a: Appointment): { title: string; body: string } | null {
  switch (a.status) {
    case "checked_in": return { title: "You're checked in", body: "Please take a seat. Your phone will buzz when the nurse is ready for you." };
    case "with_nurse": return { title: "It's your turn", body: `Please go to ${a.called_room ?? "the nurse"}${a.called_by_name ? `, ${a.called_by_name}` : ""}.` };
    case "ready_for_doctor": return { title: "Waiting for the doctor", body: "Thank you. Please wait in the waiting room; the doctor will call you next." };
    case "with_doctor": return { title: "The doctor is ready", body: `Please go to ${a.called_room ?? "the consulting room"}${a.called_by_name ? `, ${a.called_by_name}` : ""}.` };
    default: return null;
  }
}

const when = (iso: string) => new Date(iso).toLocaleString("en-ZA", {
  weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit", timeZone: TIME_ZONE });

export default function PatientHome({ token, onSignOut }: { token: string; onSignOut: () => void }) {
  const [me, setMe] = useState<Me | null>(null);
  const [family, setFamily] = useState<Patient[]>([]);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [balance, setBalance] = useState(0);
  const [withAid, setWithAid] = useState(0);
  const [view, setView] = useState<View_>("home");
  const [refreshing, setRefreshing] = useState(false);
  // The visit being prepared or moved.
  const [appt, setAppt] = useState<Appointment | null>(null);
  const [visitId, setVisitId] = useState("");
  // What to fill in on the booking screen, e.g. for a follow-up.
  const [prefill, setPrefill] = useState<BookAgain | null>(null);
  const [toSend, setToSend] = useState(0);
  const [error, setError] = useState("");
  const lastCall = useRef<Record<string, string>>({});
  const unread = useUnreadMessages(token, view);
  // Tapping "You have a new message" opens that conversation.
  const [tapped, setTapped] = useState<{ id: string } | null>(null);
  useEffect(() => onConversationTapped((id) => { setTapped({ id }); setView("messages"); }), []);
  const openVisit = (id: string) => { setVisitId(id); setView("visit"); };
  const book = (b: BookAgain | null) => { setPrefill(b); setView("book"); };
  const bookAgain = useCallback((query: string) => {
    api<BookAgain>(`/portal/book-again?${query}`, {}, token).catch(() => null).then((b) => { setPrefill(b); setView("book"); });
  }, [token]);
  /** What a notice opens, from Messages or when its notification was tapped. */
  const openNotice = useCallback((d: NoticeData) => {
    if (d.type === "visit_summary" && d.consultation_id) { setVisitId(d.consultation_id); setView("visit"); }
    else if (d.type === "visit_summary") setView("visits");
    else if (d.type === "follow_up" && d.consultation_id) bookAgain(`visit=${d.consultation_id}`);
    else if (d.type === "missed_visit" && d.appointment_id) bookAgain(`appointment=${d.appointment_id}`);
    else if (d.type === "repeat") setView("repeats");
    else if (d.type === "results") setView("results");
    else setView("home");
  }, [bookAgain]);
  useEffect(() => onNoticeTapped(openNotice), [openNotice]);

  const load = useCallback(async () => {
    try {
      const [m, f, a, st] = await Promise.all([
        api<Me>("/portal/me", {}, token),
        api<Patient[]>("/portal/me/family", {}, token),
        api<Appointment[]>("/portal/appointments", {}, token),
        api<{ balance_cents: number; awaiting_medical_aid_cents: number; to_send_medical_aid_cents: number }>("/portal/statement", {}, token),
      ]);
      setMe(m); setFamily(f); setAppts(a); setBalance(st.balance_cents); setWithAid(st.awaiting_medical_aid_cents); setToSend(st.to_send_medical_aid_cents);
      // Buzz the phone when a nurse or doctor calls the patient in, while the app is open.
      // (A push notification does this when the app is closed, in a store build.)
      for (const x of a) {
        const key = `${x.status}:${x.called_at ?? ""}`;
        const before = lastCall.current[x.id];
        lastCall.current[x.id] = key;
        if (before && before !== key && (x.status === "with_nurse" || x.status === "with_doctor") && x.called_at) {
          const msg = nowMessage(x);
          if (msg) showNotification(msg.title, msg.body);
        }
      }
    } catch (e) {
      if ((e as { status?: number }).status === 401) onSignOut();
    }
  }, [token, onSignOut]);

  useEffect(() => { load(); }, [load]);

  const people = me ? [me, ...family] : [];
  const nameOf = (id: string) => people.find((p) => p.id === id)?.first_name ?? "";
  const upcoming = appts
    .filter((a) => (["booked", "confirmed"].includes(a.status) && new Date(a.starts_at) > new Date(Date.now() - 3 * 3600e3))
      || (IN_PROGRESS.includes(a.status) && dayOf(a.starts_at) === dayOf(new Date())))
    .sort((a, b) => a.starts_at.localeCompare(b.starts_at));
  const active = upcoming.find((a) => IN_PROGRESS.includes(a.status));

  // On the day of the visit, keep checking so "it's your turn" shows up by itself.
  useEffect(() => {
    if (!active) return;
    const t = setInterval(load, 10_000);
    return () => clearInterval(t);
  }, [active?.id, load]);

  async function checkIn(id: string) {
    setError("");
    try { await api(`/portal/appointments/${id}/check-in`, { method: "POST" }, token); load(); }
    catch (e) { setError((e as Error).message); }
  }

  if (view === "book" && me) return <Book token={token} people={people} start={prefill} onDone={() => { setView("home"); load(); }} />;
  if (view === "prepare" && appt) return <Prepare appointmentId={appt.id} token={token} onDone={() => { setView("home"); load(); }} />;
  if (view === "move" && appt) return <MoveVisit appt={appt} token={token} onDone={() => { setView("home"); load(); }} />;
  if (view === "messages") return <Messages token={token} tapped={tapped} onOpen={(v) => (v === "book" ? book(null) : setView(v))} onNotice={(m) => openNotice(m.data)} onDone={() => setView("home")} />;
  if (view === "results") return <Results token={token} onDone={() => setView("home")} />;
  if (view === "visits") return <Visits token={token} onOpen={openVisit} onDone={() => setView("home")} />;
  if (view === "visit") {
    return <VisitCheckout key={visitId} id={visitId} token={token} onBook={book} onRepeats={() => setView("repeats")}
      onAsked={(id) => { setTapped({ id }); setView("messages"); }} onDone={() => setView("visits")} />;
  }
  if (view === "repeats") return <Repeats token={token} onOpenVisit={openVisit} onBook={() => book(null)} onDone={() => setView("home")} />;
  if (view === "documents" && me) {
    return <Documents token={token} people={people} onDone={() => setView("home")} />;
  }
  if ((view === "details" || view === "details-scan") && me) {
    return <Details token={token} me={me} scanNow={view === "details-scan"} onDone={() => { setView("home"); load(); }} />;
  }
  if (!me) return <ActivityIndicator style={{ flex: 1 }} size="large" color={c.primary} />;

  const next = active ?? upcoming[0];
  const nextIsToday = !!next && dayOf(next.starts_at) === dayOf(new Date());
  const now = next && nextIsToday ? nowMessage(next) : null;

  return (
    <ScrollView contentContainerStyle={s.pad}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => {
        setRefreshing(true); await load(); setRefreshing(false); }} />}>
      <Header eyebrow="MediFlow" title={`Hello, ${me.first_name}`} />

      {now ? (
        <View style={[s.ticket, (next.status === "with_nurse" || next.status === "with_doctor") && { backgroundColor: c.done }]}
          accessibilityLiveRegion="polite" accessibilityLabel={`${now.title}. ${now.body}`}>
          <Text style={s.ticketBig}>{now.title}</Text>
          <Text style={[s.ticketText, { fontSize: 19, lineHeight: 26, color: "#fff" }]}>{now.body}</Text>
          <MyPlace appointmentId={next.id} status={next.status} token={token} />
          <Text style={s.ticketText}>{when(next.starts_at)}{family.length ? `, ${nameOf(next.patient_id)}` : ""}</Text>
        </View>
      ) : next ? (
        <View style={s.ticket} accessibilityLabel={`Next appointment ${when(next.starts_at)}, check-in code ${next.reference}`}>
          <Text style={s.ticketText}>Your next appointment{family.length ? ` for ${nameOf(next.patient_id)}` : ""}</Text>
          <Text style={s.ticketBig}>{when(next.starts_at)}</Text>
          <Text style={s.ticketText}>{next.consultation_type}</Text>
          <View style={{ height: 1, backgroundColor: "rgba(255,255,255,0.35)", marginVertical: 8 }} />
          <Text style={s.ticketText}>{nextIsToday ? "When you arrive, press \"I'm here\" below, point your phone's camera at the check-in poster, or show this code at reception."
            : "Check-in code. On the day, check in here or show this code at reception."}</Text>
          <Text style={s.ticketCode}>{next.reference}</Text>
        </View>
      ) : (
        <Section>
          <Text style={s.body}>You have no upcoming appointments.</Text>
        </Section>
      )}
      {next && nextIsToday && ["booked", "confirmed"].includes(next.status) && (
        <Button title="I'm here: check me in" onPress={() => checkIn(next.id)} />
      )}
      {next && !nextIsToday && !!next.calendar_path && (
        <Button title="Add to my calendar" variant="secondary"
          onPress={() => Linking.openURL(`${API_URL}${next.calendar_path}`).catch(() => setError("Couldn't open your calendar."))} />
      )}
      <Button title="Book an appointment" variant={next && nextIsToday ? "secondary" : "primary"} onPress={() => book(null)} />
      {/* Card scanning lives on the details screen, where the card fills in the medical aid fields. */}
      <Button title="Scan my medical aid card" variant="secondary" onPress={() => setView("details-scan")} />

      {upcoming.length > 0 && <Text style={s.h2}>Upcoming</Text>}
      <UpcomingVisits visits={upcoming} nameOf={(id) => (family.length ? nameOf(id) : "")} token={token} onChanged={load}
        onPrepare={(a) => { setAppt(a); setView("prepare"); }} onMove={(a) => { setAppt(a); setView("move"); }} />
      <MyWaitlist token={token} onBooked={load} />

      {!!error && <Text style={s.error}>{error}</Text>}

      <Text style={s.h2}>Messages</Text>
      <Section>
        <Text style={s.body}>Ask the practice a question, and see the reminders and news it sent you.</Text>
        <Button title={unread ? `My messages (${unread} new)` : "My messages"} variant="secondary"
          onPress={() => { setTapped(null); setView("messages"); }} />
      </Section>

      <Text style={s.h2}>After your visit</Text>
      <Section>
        <Text style={s.body}>What the doctor said at each visit, what to pay, your documents and what is next.</Text>
        <Button title="My visits" variant="secondary" onPress={() => setView("visits")} />
        <Button title="Repeat prescriptions" variant="secondary" onPress={() => setView("repeats")} />
      </Section>

      <Text style={s.h2}>Results</Text>
      <Section>
        <Text style={s.body}>Blood test and X-ray results, once your doctor has looked at them.</Text>
        <Button title="My results" variant="secondary" onPress={() => setView("results")} />
      </Section>

      <Text style={s.h2}>Account</Text>
      <Section>
        <Text style={s.muted}>Amount you owe the practice</Text>
        <Text style={[s.h1, { color: balance > 0 ? c.ink : c.done }]}>R {(balance / 100).toFixed(2)}</Text>
        <Text style={s.muted}>{balance > 0 ? "Pay at reception by card, cash or EFT." : "Nothing to pay now."}</Text>
        {withAid > 0 && <Text style={s.body}>R {(withAid / 100).toFixed(2)} has been sent to your medical aid. You only pay what they don&apos;t cover.</Text>}
        {toSend > 0 && <Text style={s.body}>R {(toSend / 100).toFixed(2)} is to be sent to your medical aid. You don&apos;t have to pay this part now.</Text>}
      </Section>

      {family.length > 0 && (
        <>
          <Text style={s.h2}>Family</Text>
          <Section>
            {family.map((f) => <Text key={f.id} style={s.body}>{f.first_name} {f.last_name}</Text>)}
            <Text style={s.small}>You can book for them too. Ask reception to add another family member.</Text>
          </Section>
        </>
      )}

      <Text style={s.h2}>Documents</Text>
      <Section>
        <Text style={s.body}>Scan your medical aid card, prescriptions and sick notes. Send a sick note to your employer straight from here.</Text>
        <Button title="My documents" variant="secondary" onPress={() => setView("documents")} />
      </Section>

      <Text style={s.h2}>Your details</Text>
      <Section>
        <Text style={s.body}>{me.mobile_number ?? "No cellphone number"}</Text>
        <Text style={s.body}>{me.medical_aid_scheme ? `${me.medical_aid_scheme}, member ${me.medical_aid_number ?? "?"}` : "Private patient (no medical aid)"}</Text>
        {(me.allergies?.length ?? 0) > 0 && <Text style={[s.bold, { color: c.alert }]}>Allergies: {me.allergies!.join(", ")}</Text>}
        <Button title="Update my details" variant="secondary" onPress={() => setView("details")} />
      </Section>

      <Text style={s.muted}>Need help? Phone the practice and reception can book or change appointments for you.</Text>
      <Button title="Sign out" variant="quiet" onPress={onSignOut} />
    </ScrollView>
  );
}

const CHANNELS = [
  { value: "app", label: "Notifications in this app" },
  { value: "sms", label: "SMS" },
  { value: "whatsapp", label: "WhatsApp" },
  { value: "email", label: "Email" },
];

// Medical aid cards are scanned from "Update my details", where the card fills in the form.
const SCAN_HERE: DocKind[] = ["prescription", "sick_note"];

function Details({ token, me, onDone, scanNow = false }: {
  token: string; me: Me; onDone: () => void; scanNow?: boolean;
}) {
  const [form, setForm] = useState({
    mobile_number: me.mobile_number ?? "", email: me.email ?? "",
    medical_aid_scheme: me.medical_aid_scheme ?? "", medical_aid_plan: me.medical_aid_plan ?? "",
    medical_aid_number: me.medical_aid_number ?? "", dependant_code: me.dependant_code ?? "",
    contact_channel: me.contact_channel,
  });
  const [error, setError] = useState("");
  const set = (k: keyof typeof form) => (v: string) => setForm({ ...form, [k]: v });

  async function save() {
    setError("");
    try {
      const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v === "" ? null : v]));
      await api("/portal/me", { method: "PATCH", body: JSON.stringify(body) }, token);
      onDone();
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Header title="Your details" subtitle="Keep these up to date so your medical aid claims go through." />
      <Field label="Cellphone" keyboardType="phone-pad" value={form.mobile_number} onChangeText={set("mobile_number")} />
      <Field label="Email" keyboardType="email-address" autoCapitalize="none" value={form.email} onChangeText={set("email")} />
      <Text style={s.label}>How should we contact you?</Text>
      {CHANNELS.map((ch) => (
        <Pressable key={ch.value} accessibilityRole="radio" accessibilityState={{ selected: form.contact_channel === ch.value }}
          onPress={() => set("contact_channel")(ch.value)}
          style={[s.chip, { alignItems: "flex-start" }, form.contact_channel === ch.value && s.chipOn]}>
          <Text style={[s.body, form.contact_channel === ch.value && { color: "#fff" }]}>{ch.label}</Text>
        </Pressable>
      ))}
      <Text style={s.h2}>Medical aid</Text>
      <Text style={s.muted}>Scan the front of your card and we&apos;ll fill in the details for you to check.</Text>
      <CardScanButton path="/portal/medical-aid-card" token={token} autoStart={scanNow} onRead={(d) => setForm((f) => ({
        ...f,
        medical_aid_scheme: d.medical_aid_scheme ?? f.medical_aid_scheme,
        medical_aid_plan: d.medical_aid_plan ?? f.medical_aid_plan,
        medical_aid_number: d.medical_aid_number ?? f.medical_aid_number,
        dependant_code: d.dependant_code ?? f.dependant_code,
      }))} />
      <Pick label="Scheme" options={[{ value: "", label: "None, I pay cash" }, ...MEDICAL_AID_SCHEMES]}
        value={form.medical_aid_scheme} onChange={set("medical_aid_scheme")} other />
      {!!form.medical_aid_scheme && (
        <>
          <Field label="Plan" value={form.medical_aid_plan} onChangeText={set("medical_aid_plan")} placeholder="As printed on your card" />
          <Field label="Membership number" value={form.medical_aid_number} onChangeText={set("medical_aid_number")} />
          <Pick label="Dependant code (on your card)" options={DEPENDANT_CODES} value={form.dependant_code} onChange={set("dependant_code")} />
        </>
      )}
      {!!error && <Text style={s.error}>{error}</Text>}
      <Button title="Save details" onPress={save} />
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}

function nextDays(n: number): Date[] {
  const d = new Date();
  return Array.from({ length: n }, (_, i) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + i));
}

const isoDay = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

function Book({ token, people, onDone, start = null }: { token: string; people: Patient[]; onDone: () => void; start?: BookAgain | null }) {
  const [forId, setForId] = useState(start?.patient_id ?? people[0]?.id);
  const [doctors, setDoctors] = useState<Practitioner[]>([]);
  const [doctorId, setDoctorId] = useState<string>();
  // Three weeks from today, or around the day the doctor asked for.
  const ahead = start?.day ? nextDays(400).findIndex((d) => isoDay(d) === start.day) : -1;
  const skip = Math.max(0, ahead - 7);
  const [day, setDay] = useState(() => (ahead > 0 ? nextDays(ahead + 1)[ahead] : nextDays(2)[1]));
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
    api<Practitioner[]>("/portal/practitioners", {}, token).then((d) => {
      setDoctors(d);
      setDoctorId((d.find((x) => x.id === start?.practitioner_id) ?? d[0])?.id);
    });
  }, [token, start]);

  useEffect(() => {
    if (!doctorId) return;
    setSlots(null); setPicked(null);
    let current = true;
    api<string[]>(`/portal/availability?practitioner_id=${doctorId}&day=${isoDay(day)}&visit_type=${encodeURIComponent(visitType)}`, {}, token)
      .then((r) => { if (current) setSlots(r); }).catch(() => { if (current) setSlots([]); });
    setClosed("");
    api<{ reason: string | null }>(`/portal/availability/closed?practitioner_id=${doctorId}&day=${isoDay(day)}`, {}, token)
      .then((r) => { if (current) setClosed(r.reason ?? ""); }).catch(() => {});
    return () => { current = false; };
  }, [doctorId, day, token, visitType, tries]);

  async function book(slot: string) {
    setError("");
    try {
      setBooked(await api<Appointment>("/portal/appointments?source=patient_app", {
        method: "POST",
        body: JSON.stringify({ starts_at: slot, practitioner_id: doctorId, for_patient_id: forId,
          consultation_type: visitType }),
      }, token));
      setPicked(null);
    } catch (e) {
      setError((e as Error).message);
      setPicked(null);
      setTries((n) => n + 1);
    }
  }

  const who = people.find((p) => p.id === forId);
  const doctor = doctors.find((d) => d.id === doctorId);
  const hhmm = (iso: string) => new Date(iso).toLocaleTimeString("en-ZA", { hour: "2-digit", minute: "2-digit", timeZone: TIME_ZONE });

  if (booked) return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title="You're booked" />
      <View style={s.ticket}>
        <Text style={s.ticketText}>{booked.patient_name ?? who?.first_name}{doctor ? ` with ${doctor.full_name}` : ""}</Text>
        <Text style={s.ticketBig}>{when(booked.starts_at)}</Text>
        <Text style={s.ticketText}>{booked.consultation_type}</Text>
        <View style={{ height: 1, backgroundColor: "#7E66B5", marginVertical: 8 }} />
        <Text style={s.ticketText}>Check-in code. Type it at the waiting-room tablet or show reception.</Text>
        <Text style={s.ticketCode}>{booked.reference}</Text>
      </View>
      <Button title="Done" onPress={onDone} />
    </ScrollView>
  );

  const Chips = <T extends { id: string }>({ items, value, onPick, text }: {
    items: T[]; value?: string; onPick: (id: string) => void; text: (t: T) => string }) => (
    <View style={[s.row, { flexWrap: "wrap" }]}>
      {items.map((it) => (
        <Pressable key={it.id} accessibilityRole="radio" accessibilityState={{ selected: it.id === value }}
          onPress={() => onPick(it.id)} style={[s.chip, it.id === value && s.chipOn]}>
          <Text style={[s.bold, it.id === value && { color: "#fff" }]}>{text(it)}</Text>
        </Pressable>
      ))}
    </View>
  );

  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title="Book an appointment" />
      {people.length > 1 && (
        <>
          <Text style={s.label}>Who is it for?</Text>
          <Chips items={people} value={forId} onPick={setForId} text={(p) => p.first_name} />
        </>
      )}
      <Pick label="What is the visit for?" options={types.map((t) => t.name)} value={visitType} onChange={setVisitType} />
      {!!aboutType(type) && <Text style={s.muted}>{aboutType(type)}</Text>}
      <Text style={s.label}>Doctor</Text>
      <Chips items={doctors} value={doctorId} onPick={setDoctorId} text={(d) => d.full_name} />
      <Text style={s.label}>Day</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
        {nextDays(skip + 21).slice(skip).map((d) => {
          const on = isoDay(d) === isoDay(day);
          return (
            <Pressable key={isoDay(d)} onPress={() => setDay(d)} accessibilityRole="radio"
              accessibilityState={{ selected: on }} style={[s.chip, on && s.chipOn]}>
              <Text style={[s.small, on && { color: "#E9E2F6" }]}>{d.toLocaleDateString("en-ZA", { weekday: "short" })}</Text>
              <Text style={[s.big, on && { color: "#fff" }]}>{d.getDate()}</Text>
              <Text style={[s.small, on && { color: "#E9E2F6" }]}>{d.toLocaleDateString("en-ZA", { month: "short" })}</Text>
            </Pressable>
          );
        })}
      </ScrollView>
      <Text style={s.label}>Time</Text>
      {slots === null && <ActivityIndicator color={c.primary} />}
      {slots?.length === 0 && <Text style={closed ? s.notice : s.muted}>{closed || "No open times left on this day."} Try another day or doctor.</Text>}
      <View style={[s.row, { flexWrap: "wrap" }]}>
        {slots?.map((slot) => (
          <Pressable key={slot} accessibilityRole="button" onPress={() => setPicked(slot)}
            style={[s.chip, { minWidth: 96 }, picked === slot && s.chipOn]}>
            <Text style={[s.bold, picked === slot && { color: "#fff" }]}>{hhmm(slot)}</Text>
          </Pressable>
        ))}
      </View>
      {picked && (
        <Section>
          <Text style={s.body}>Book {who && people.length > 1 && who.id !== people[0].id ? who.first_name : "yourself"}
            {doctor ? ` with ${doctor.full_name}` : ""} on {when(picked)} for {visitType.toLowerCase()}?</Text>
          <Button title="Yes, book it" onPress={() => book(picked)} />
          <Button title="Choose another time" variant="quiet" onPress={() => setPicked(null)} />
        </Section>
      )}
      {!!error && <Text style={s.error}>{error}</Text>}
      <JoinWaitlist token={token} patientId={forId} doctorId={doctorId} doctorName={doctor?.full_name} visitType={visitType} />
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}

function Documents({ token, people, onDone }: { token: string; people: Patient[]; onDone: () => void }) {
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [scanning, setScanning] = useState<DocKind | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api<Doc[]>("/portal/documents", {}, token).then(setDocs).catch((e) => setError(e.message));
  }, [token]);
  useEffect(() => { load(); }, [load]);

  const nameOf = (id: string) => (people.length > 1 ? people.find((p) => p.id === id)?.first_name : undefined);

  if (scanning) {
    return (
      <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
        <Header title="Scan a document" subtitle="A prescription or a sick note" />
        <ScanForm kind={scanning} kinds={SCAN_HERE} people={people} onSave={uploadDoc("/portal/documents", token)}
          onDone={() => { setScanning(null); load(); }} />
      </ScrollView>
    );
  }

  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title="My documents" subtitle="Only you and your practice can see these." />
      {SCAN_HERE.map((k) => <Button key={k} title={KIND[k].scan} variant="secondary" onPress={() => setScanning(k)} />)}
      <Text style={s.small}>To scan your medical aid card, go to Update my details. It fills in your details from the card.</Text>
      {!!error && <Text style={s.error}>{error}</Text>}
      {docs === null && !error && <ActivityIndicator color={c.primary} />}
      {KINDS.map((k) => {
        const list = (docs ?? []).filter((d) => d.kind === k);
        if (!list.length) return null;
        return (
          <View key={k} style={{ gap: 10 }}>
            <Text style={s.h2}>{KIND[k].label}{list.length > 1 ? "s" : ""}</Text>
            {list.map((d) => (
              <DocCard key={d.id} doc={d} token={token} filePath={`/portal/documents/${d.id}/file`}
                owner={nameOf(d.patient_id)}
                onRemove={d.added_by_patient
                  ? async () => {
                    try { await api(`/portal/documents/${d.id}/remove`, { method: "POST" }, token); load(); }
                    catch (e) { setError((e as Error).message); }
                  }
                  : undefined} />
            ))}
          </View>
        );
      })}
      {docs?.length === 0 && <Text style={s.muted}>Nothing scanned yet.</Text>}
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}


function Results({ token, onDone }: { token: string; onDone: () => void }) {
  const [results, setResults] = useState<PatientResult[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<PatientResult[]>("/portal/results", {}, token).then(setResults).catch((e) => setError(e.message));
  }, [token]);
  const many = new Set((results ?? []).map((r) => r.patient_id)).size > 1;
  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title="My results" subtitle="Your doctor looks at every result and adds a note before it shows here." />
      {!!error && <Text style={s.error}>{error}</Text>}
      {results === null && !error && <ActivityIndicator color={c.primary} />}
      {results?.length === 0 && <Text style={s.muted}>No results yet.</Text>}
      {results?.map((r) => {
        const tone = r.patient_flag === "see_doctor" ? c.alert : r.patient_flag === "no_action" ? c.waiting : c.done;
        return (
          <View key={r.id} style={[s.listItem, { borderLeftColor: tone, gap: 6 }]}>
            <Text style={s.bold}>{r.title}{many ? `, ${r.patient_name.split(" ")[0]}` : ""}</Text>
            <Text style={s.small}>{new Date(r.taken_on).toLocaleDateString("en-ZA", { day: "numeric", month: "long", year: "numeric" })}</Text>
            <Text style={[s.bold, { color: tone }]}>{r.patient_flag_label}</Text>
            {!!r.patient_note && <Text style={s.body}>Your doctor says: “{r.patient_note}”</Text>}
            {r.kind === "lab" ? r.values.map((v, i) => (
              <Text key={i} style={[s.body, !!v.flag && { color: c.alert }]}>
                {v.name}: {v.value} {v.unit}{v.flag ? ` (${FLAG_TEXT[v.flag]})` : ""}
                {rangeText(v.low, v.high) ? <Text style={s.small}>{`  normal ${rangeText(v.low, v.high)}`}</Text> : null}
              </Text>
            )) : !!r.impression && <Text style={s.body}>{r.impression}</Text>}
            {r.has_file && <Text style={s.small}>The full report is in the patient portal on the practice website.</Text>}
          </View>
        );
      })}
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}


function Visits({ token, onOpen, onDone }: { token: string; onOpen: (id: string) => void; onDone: () => void }) {
  const [visits, setVisits] = useState<Visit[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Visit[]>("/portal/visits", {}, token).then(setVisits).catch((e) => setError(e.message));
  }, [token]);
  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title="My visits" subtitle="Your doctor's summary of each visit." />
      {!!error && <Text style={s.error}>{error}</Text>}
      {!visits && !error && <ActivityIndicator color={c.primary} />}
      {visits?.length === 0 && <Text style={s.muted}>No visit summaries yet. They appear here after the doctor finishes your visit.</Text>}
      {visits?.map((v) => (
        <Section key={v.id} title={new Date(v.seen_on).toLocaleDateString("en-ZA", { day: "numeric", month: "long", year: "numeric", timeZone: TIME_ZONE })}>
          <Text style={s.muted}>{v.patient_name}, seen by {v.doctor_name}</Text>
          <Text style={s.body}>{v.summary}</Text>
          <Button title="Documents and what to pay" variant="secondary" onPress={() => onOpen(v.id)} />
        </Section>
      ))}
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}
