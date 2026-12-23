import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, Text, View } from "react-native";
import { TIME_ZONE, api, shortWhen, time, type Appointment } from "../api";
import type { Prep, VisitType, WaitlistEntry } from "../beforeVisit";
import { Button, Header, Pick, Section, StatusPill, c, s } from "../ui";

type Practitioner = { id: string; full_name: string };
const CHANGEABLE = ["booked", "confirmed"];

const longWhen = (iso: string) => new Date(iso).toLocaleString("en-ZA", {
  weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit", timeZone: TIME_ZONE });
/** Today, or a day after it, as the practice's calendar has it: "2026-12-22". */
const dayFrom = (n: number) => new Date(Date.now() + n * 86_400_000).toLocaleDateString("en-CA", { timeZone: TIME_ZONE });

/** What the practice lets patients book. Practices that set nothing up get the usual list. */
export function useVisitTypes(token: string, usual: string[]): VisitType[] {
  const [types, setTypes] = useState<VisitType[]>([]);
  useEffect(() => { api<VisitType[]>("/portal/visit-types", {}, token).then(setTypes).catch(() => {}); }, [token]);
  return types.length ? types : usual.map((name) => ({ name, minutes: 0, price_cents: null }));
}

/** The coming visits, each with what the patient can do about it. */
export function UpcomingVisits({ visits, nameOf, token, onChanged, onPrepare, onMove }: {
  visits: Appointment[]; nameOf: (patientId: string) => string; token: string; onChanged: () => void;
  onPrepare: (a: Appointment) => void; onMove: (a: Appointment) => void;
}) {
  const [cancelling, setCancelling] = useState<string | null>(null);
  const [ready, setReady] = useState<Record<string, boolean>>({});
  const [error, setError] = useState("");
  const ids = visits.filter((a) => CHANGEABLE.includes(a.status)).map((a) => a.id).join(",");
  useEffect(() => {
    for (const id of ids ? ids.split(",") : []) {
      api<Prep>(`/portal/appointments/${id}/prep`, {}, token).then((p) => setReady((r) => ({ ...r, [id]: p.all_done }))).catch(() => {});
    }
  }, [ids, token]);

  async function send(a: Appointment, what: "confirm" | "cancel") {
    setError("");
    try { await api(`/portal/appointments/${a.id}/${what}`, { method: "POST" }, token); setCancelling(null); }
    catch (e) { setError((e as Error).message); }
    onChanged();
  }

  return (
    <>
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      {visits.map((a) => (
        <View key={a.id} style={[s.listItem, { borderLeftColor: c.primary, gap: 8 }]}>
          <Text style={s.bold}>{longWhen(a.starts_at)}</Text>
          <Text style={s.muted}>{a.consultation_type}{nameOf(a.patient_id) ? `, for ${nameOf(a.patient_id)}` : ""}</Text>
          <StatusPill status={a.status} />
          {CHANGEABLE.includes(a.status) && (cancelling === a.id ? (
            <>
              <Text style={s.bold}>Cancel this appointment?</Text>
              <Button title="Yes, cancel it" variant="danger" onPress={() => send(a, "cancel")} />
              <Button title="No, keep it" variant="quiet" onPress={() => setCancelling(null)} />
            </>
          ) : (
            <>
              {a.status === "booked" && <Button title="I'm coming" onPress={() => send(a, "confirm")} />}
              {a.id in ready && <Button title={ready[a.id] ? "See what you filled in" : "Get ready for this visit"} variant="secondary" onPress={() => onPrepare(a)} />}
              <View style={[s.row, { justifyContent: "space-around" }]}>
                <Button title="Move" variant="quiet" onPress={() => onMove(a)} />
                <Button title="Cancel" variant="quiet" onPress={() => { setError(""); setCancelling(a.id); }} />
              </View>
            </>
          ))}
        </View>
      ))}
    </>
  );
}

/** Pick another time. The booking stays where it is until the new time is theirs. */
export function MoveVisit({ appt, token, onDone }: { appt: Appointment; token: string; onDone: () => void }) {
  const now = new Date(appt.starts_at).toLocaleDateString("en-CA", { timeZone: TIME_ZONE });
  const days = Array.from({ length: 21 }, (_, i) => dayFrom(i));
  const [doctors, setDoctors] = useState<Practitioner[]>([]);
  const [doctorId, setDoctorId] = useState(appt.practitioner_id ?? "");
  const [day, setDay] = useState(days.includes(now) ? now : days[1]);
  const [slots, setSlots] = useState<string[] | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [tries, setTries] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Practitioner[]>("/portal/practitioners", {}, token)
      .then((d) => { setDoctors(d); setDoctorId((id) => id || d[0]?.id || ""); }).catch((e) => setError(e.message));
  }, [token]);
  useEffect(() => {
    if (!doctorId) return;
    let current = true;
    setSlots(null); setPicked(null);
    api<string[]>(`/portal/availability?practitioner_id=${doctorId}&day=${day}&moving=${appt.id}`, {}, token)
      .then((r) => { if (current) setSlots(r.filter((x) => !(doctorId === appt.practitioner_id && Date.parse(x) === Date.parse(appt.starts_at)))); })
      .catch(() => { if (current) setSlots([]); });
    return () => { current = false; };
  }, [appt.id, appt.practitioner_id, appt.starts_at, token, doctorId, day, tries]);

  async function move() {
    setBusy(true); setError("");
    try {
      await api(`/portal/appointments/${appt.id}/move`, { method: "POST", body: JSON.stringify({ starts_at: picked, practitioner_id: doctorId }) }, token);
      onDone();
    } catch (e) { setError((e as Error).message); setTries((n) => n + 1); setBusy(false); }
  }

  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title="Move your appointment" subtitle={`Now ${longWhen(appt.starts_at)}. You keep this time until you pick a new one.`} />
      <Pick label="Doctor" options={doctors.map((d) => ({ value: d.id, label: d.full_name }))} value={doctorId} onChange={(v) => v && setDoctorId(v)} />
      <Text style={s.label}>Day</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
        {days.map((d) => {
          const on = d === day;
          const part = (o: Intl.DateTimeFormatOptions) => new Date(`${d}T12:00:00`).toLocaleDateString("en-ZA", o);
          return (
            <Pressable key={d} onPress={() => setDay(d)} accessibilityRole="radio" accessibilityState={{ selected: on }}
              accessibilityLabel={part({ weekday: "long", day: "numeric", month: "long" })} style={[s.chip, on && s.chipOn]}>
              <Text style={[s.small, on && { color: "#fff" }]}>{part({ weekday: "short" })}</Text>
              <Text style={[s.big, on && { color: "#fff" }]}>{Number(d.slice(8))}</Text>
              <Text style={[s.small, on && { color: "#fff" }]}>{part({ month: "short" })}</Text>
            </Pressable>
          );
        })}
      </ScrollView>
      <Text style={s.label}>Time</Text>
      {slots === null && !error && <ActivityIndicator color={c.primary} />}
      {slots?.length === 0 && <Text style={s.muted}>No open times on this day. Try another day or doctor.</Text>}
      <View style={[s.row, { flexWrap: "wrap" }]}>
        {slots?.map((slot) => (
          <Pressable key={slot} accessibilityRole="radio" accessibilityState={{ selected: picked === slot }} onPress={() => setPicked(slot)}
            style={[s.chip, { minWidth: 96 }, picked === slot && s.chipOn]}>
            <Text style={[s.bold, picked === slot && { color: "#fff" }]}>{time(slot)}</Text>
          </Pressable>
        ))}
      </View>
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      {picked && <Button title={busy ? "Moving…" : `Move to ${shortWhen(picked)}`} disabled={busy} onPress={move} />}
      <Button title="Keep it where it is" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}

const PERIODS = [{ value: "7", label: "The next week" }, { value: "14", label: "The next 2 weeks" }, { value: "30", label: "The next month" }];
const PARTS = [{ value: "any", label: "Any time" }, { value: "morning", label: "Morning" }, { value: "afternoon", label: "Afternoon" }];

/** For when no open time suits: we message the patient when an earlier one opens up. */
export function JoinWaitlist({ token, patientId, doctorId, doctorName, visitType }: {
  token: string; patientId?: string; doctorId?: string; doctorName?: string; visitType: string;
}) {
  const [open, setOpen] = useState(false);
  const [days, setDays] = useState("7");
  const [part, setPart] = useState("any");
  const [anyDoctor, setAnyDoctor] = useState("any");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const [error, setError] = useState("");
  async function join() {
    setBusy(true); setError("");
    try {
      const e = await api<WaitlistEntry>("/portal/waitlist", { method: "POST", body: JSON.stringify({
        for_patient_id: patientId, practitioner_id: anyDoctor === "any" ? null : doctorId ?? null, from_day: dayFrom(0), to_day: dayFrom(Number(days)),
        part_of_day: part, visit_type: visitType }) }, token);
      setDone(`${e.patient_name} is on the waiting list. We'll message you when a time opens up.`);
      setOpen(false);
    } catch (err) { setError((err as Error).message); }
    setBusy(false);
  }
  if (!open) return (
    <>
      {!!done && <Text style={s.notice} accessibilityLiveRegion="polite">{done}</Text>}
      <Button title="No time that suits you? Join the waiting list" variant="secondary" onPress={() => { setDone(""); setOpen(true); }} />
    </>
  );
  return (
    <Section title="Waiting list">
      <Text style={s.body}>We message you when an earlier time opens up. You have 30 minutes to take it.</Text>
      <Pick label="When?" options={PERIODS} value={days} onChange={(v) => v && setDays(v)} />
      <Pick label="Time of day" options={PARTS} value={part} onChange={(v) => v && setPart(v)} />
      <Pick label="Doctor" options={[{ value: "any", label: "Any doctor" }, { value: "this", label: doctorName ?? "This doctor" }]} value={anyDoctor} onChange={(v) => v && setAnyDoctor(v)} />
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      <Button title={busy ? "Saving…" : "Join the waiting list"} disabled={busy} onPress={join} />
      <Button title="Not now" variant="quiet" onPress={() => setOpen(false)} />
    </Section>
  );
}

/** Where this family is waiting for an earlier time. An offered time can be taken here. */
export function MyWaitlist({ token, onBooked }: { token: string; onBooked: () => void }) {
  const [rows, setRows] = useState<WaitlistEntry[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const load = useCallback(() => api<WaitlistEntry[]>("/portal/waitlist", {}, token).then(setRows).catch(() => {}), [token]);
  useEffect(() => { load(); }, [load]);
  // Offers last 30 minutes, so look for new ones while somebody is waiting.
  const waiting = rows.length > 0;
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(load, 30_000);
    return () => clearInterval(t);
  }, [waiting, load]);
  async function run(path: string, done: string) {
    setError(""); setMessage("");
    try { await api(path, { method: "POST" }, token); setMessage(done); if (path.includes("/accept")) onBooked(); }
    catch (e) { setError((e as Error).message); }
    load();
  }
  if (!rows.length && !message && !error) return null;
  const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-ZA", { day: "numeric", month: "short" });
  return (
    <>
      <Text style={s.h2}>Waiting for an earlier time</Text>
      {!!message && <Text style={s.notice} accessibilityLiveRegion="polite">{message}</Text>}
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      {rows.map((e) => (
        <View key={e.id} style={[s.listItem, { borderLeftColor: e.offer ? c.waiting : c.line, gap: 8 }]}>
          <Text style={s.bold}>{e.patient_name}</Text>
          <Text style={s.muted}>{day(e.from_day)} to {day(e.to_day)}{e.part_of_day === "any" ? "" : `, ${e.part_of_day}s`}, with {e.practitioner_name || "any doctor"}</Text>
          {e.offer ? (
            <>
              <Text style={s.notice}>A time opened up: {longWhen(e.offer.starts_at)} with {e.offer.practitioner_name}. Take it before {time(e.offer.expires_at)}, or we ask the next person.</Text>
              <Button title="Yes, book it" onPress={() => run(`/portal/waitlist/offers/${e.offer!.id}/accept?source=patient_app`, "Booked. You can see it under Upcoming.")} />
              <Button title="No, thank you" variant="quiet" onPress={() => run(`/portal/waitlist/offers/${e.offer!.id}/decline`, "Thank you. We'll keep looking for another time.")} />
            </>
          ) : <Button title="Stop waiting" variant="quiet" onPress={() => run(`/portal/waitlist/${e.id}/cancel`, "You're off the waiting list.")} />}
        </View>
      ))}
    </>
  );
}
