import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { FLAG_TEXT, TIME_ZONE, api, rangeText, type Appointment, type Patient, type PatientResult } from "../api";
import { CardScanButton, DocCard, KIND, KINDS, ScanForm, uploadDoc, type Doc, type DocKind } from "../documents";
import { DEPENDANT_CODES, MEDICAL_AID_SCHEMES, PATIENT_VISIT_TYPES } from "../options";
import { Button, Field, Header, Pick, Section, StatusPill, c, s } from "../ui";

type Me = Patient & { mobile_number: string | null; email: string | null; contact_channel: string;
  medical_aid_plan: string | null; dependant_code: string | null };
type Practitioner = { id: string; full_name: string };
type View_ = "home" | "book" | "details" | "details-scan" | "documents" | "results";

const when = (iso: string) => new Date(iso).toLocaleString("en-ZA", {
  weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit", timeZone: TIME_ZONE });

export default function PatientHome({ token, onSignOut }: { token: string; onSignOut: () => void }) {
  const [me, setMe] = useState<Me | null>(null);
  const [family, setFamily] = useState<Patient[]>([]);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [balance, setBalance] = useState(0);
  const [view, setView] = useState<View_>("home");
  const [refreshing, setRefreshing] = useState(false);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [m, f, a, st] = await Promise.all([
        api<Me>("/portal/me", {}, token),
        api<Patient[]>("/portal/me/family", {}, token),
        api<Appointment[]>("/portal/appointments", {}, token),
        api<{ balance_cents: number }>("/portal/statement", {}, token),
      ]);
      setMe(m); setFamily(f); setAppts(a); setBalance(st.balance_cents);
    } catch (e) {
      if ((e as { status?: number }).status === 401) onSignOut();
    }
  }, [token, onSignOut]);

  useEffect(() => { load(); }, [load]);

  const people = me ? [me, ...family] : [];
  const nameOf = (id: string) => people.find((p) => p.id === id)?.first_name ?? "";
  const upcoming = appts
    .filter((a) => ["booked", "confirmed", "checked_in"].includes(a.status) && new Date(a.starts_at) > new Date(Date.now() - 3 * 3600e3))
    .sort((a, b) => a.starts_at.localeCompare(b.starts_at));

  if (view === "book") return <Book token={token} people={people} onDone={() => { setView("home"); load(); }} />;
  if (view === "results") return <Results token={token} onDone={() => setView("home")} />;
  if (view === "documents" && me) {
    return <Documents token={token} people={people} onDone={() => setView("home")} />;
  }
  if ((view === "details" || view === "details-scan") && me) {
    return <Details token={token} me={me} scanNow={view === "details-scan"} onDone={() => { setView("home"); load(); }} />;
  }
  if (!me) return <ActivityIndicator style={{ flex: 1 }} size="large" color={c.jacaranda} />;

  const next = upcoming[0];

  return (
    <ScrollView contentContainerStyle={s.pad}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => {
        setRefreshing(true); await load(); setRefreshing(false); }} />}>
      <Header eyebrow="MediFlow" title={`Hello, ${me.first_name}`} />

      {next ? (
        <View style={s.ticket} accessibilityLabel={`Next appointment ${when(next.starts_at)}, check-in code ${next.reference}`}>
          <Text style={s.ticketText}>Your next appointment{family.length ? ` for ${nameOf(next.patient_id)}` : ""}</Text>
          <Text style={s.ticketBig}>{when(next.starts_at)}</Text>
          <Text style={s.ticketText}>{next.consultation_type}</Text>
          <View style={{ height: 1, backgroundColor: "#7E66B5", marginVertical: 8 }} />
          <Text style={s.ticketText}>Check-in code. Type it at the waiting-room tablet or show reception.</Text>
          <Text style={s.ticketCode}>{next.reference}</Text>
        </View>
      ) : (
        <Section>
          <Text style={s.body}>You have no upcoming appointments.</Text>
        </Section>
      )}
      <Button title="Book an appointment" onPress={() => setView("book")} />
      {/* Card scanning lives on the details screen, where the card fills in the medical aid fields. */}
      <Button title="Scan my medical aid card" variant="secondary" onPress={() => setView("details-scan")} />

      {upcoming.length > 0 && <Text style={s.h2}>Upcoming</Text>}
      {upcoming.map((a) => (
        <View key={a.id} style={[s.listItem, { borderLeftColor: c.jacaranda }]}>
          <Text style={s.bold}>{when(a.starts_at)}</Text>
          <Text style={s.muted}>{a.consultation_type}{family.length ? `, for ${nameOf(a.patient_id)}` : ""}</Text>
          <View style={[s.row, { justifyContent: "space-between", marginTop: 6 }]}>
            <StatusPill status={a.status} />
            {a.status !== "checked_in" && confirming !== a.id && (
              <Pressable accessibilityRole="button" onPress={() => { setError(""); setConfirming(a.id); }}>
                <Text style={[s.bold, { color: c.alert }]}>Cancel</Text>
              </Pressable>
            )}
          </View>
          {confirming === a.id && (
            <View style={{ gap: 8, marginTop: 8 }}>
              <Text style={s.bold}>Cancel this appointment?</Text>
              <Button title="Yes, cancel it" variant="danger" onPress={async () => {
                try { await api(`/portal/appointments/${a.id}/cancel`, { method: "POST" }, token); setConfirming(null); load(); }
                catch (e) { setError((e as Error).message); }
              }} />
              <Button title="No, keep it" variant="quiet" onPress={() => setConfirming(null)} />
            </View>
          )}
        </View>
      ))}

      {!!error && <Text style={s.error}>{error}</Text>}

      <Text style={s.h2}>Results</Text>
      <Section>
        <Text style={s.body}>Blood test and X-ray results, once your doctor has looked at them.</Text>
        <Button title="My results" variant="secondary" onPress={() => setView("results")} />
      </Section>

      <Text style={s.h2}>Account</Text>
      <Section>
        <Text style={s.muted}>Amount you owe the practice</Text>
        <Text style={[s.h1, { color: balance > 0 ? c.ink : c.done }]}>R {(balance / 100).toFixed(2)}</Text>
        <Text style={s.muted}>{balance > 0 ? "Pay at reception by card, cash or EFT." : "You're all paid up."}</Text>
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

function Book({ token, people, onDone }: { token: string; people: Patient[]; onDone: () => void }) {
  const [forId, setForId] = useState(people[0]?.id);
  const [doctors, setDoctors] = useState<Practitioner[]>([]);
  const [doctorId, setDoctorId] = useState<string>();
  const [day, setDay] = useState(nextDays(2)[1]);
  const [slots, setSlots] = useState<string[] | null>(null);
  const [visitType, setVisitType] = useState(PATIENT_VISIT_TYPES[0]);
  const [picked, setPicked] = useState<string | null>(null);
  const [booked, setBooked] = useState<Appointment | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Practitioner[]>("/portal/practitioners", {}, token).then((d) => {
      setDoctors(d);
      if (d[0]) setDoctorId(d[0].id);
    });
  }, [token]);

  useEffect(() => {
    if (!doctorId) return;
    setSlots(null);
    api<string[]>(`/portal/availability?practitioner_id=${doctorId}&day=${isoDay(day)}`, {}, token)
      .then(setSlots).catch(() => setSlots([]));
  }, [doctorId, day, token]);

  async function book(slot: string) {
    setError("");
    try {
      setBooked(await api<Appointment>("/portal/appointments?source=patient_app", {
        method: "POST",
        body: JSON.stringify({ starts_at: slot, practitioner_id: doctorId, for_patient_id: forId,
          consultation_type: visitType || PATIENT_VISIT_TYPES[0] }),
      }, token));
      setPicked(null);
    } catch (e) {
      setError((e as Error).message);
      setPicked(null);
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
      <Pick label="What is the visit for?" options={PATIENT_VISIT_TYPES} value={visitType} onChange={setVisitType} />
      <Text style={s.label}>Doctor</Text>
      <Chips items={doctors} value={doctorId} onPick={setDoctorId} text={(d) => d.full_name} />
      <Text style={s.label}>Day</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
        {nextDays(21).map((d) => {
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
      {slots === null && <ActivityIndicator color={c.jacaranda} />}
      {slots?.length === 0 && <Text style={s.muted}>No open times on this day. Try another day or doctor.</Text>}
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
            {doctor ? ` with ${doctor.full_name}` : ""} on {when(picked)} for {(visitType || PATIENT_VISIT_TYPES[0]).toLowerCase()}?</Text>
          <Button title="Yes, book it" onPress={() => book(picked)} />
          <Button title="Choose another time" variant="quiet" onPress={() => setPicked(null)} />
        </Section>
      )}
      {!!error && <Text style={s.error}>{error}</Text>}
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
      {docs === null && !error && <ActivityIndicator color={c.jacaranda} />}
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
      {results === null && !error && <ActivityIndicator color={c.jacaranda} />}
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
