import { StatusBar } from "expo-status-bar";
import { useCallback, useEffect, useState } from "react";
import {
  ActivityIndicator,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import {
  PRACTICE_ID,
  api,
  clearToken,
  loadToken,
  saveToken,
  type Appointment,
  type Patient,
} from "./src/api";

// Designed for elderly patients too: large text and buttons, plain words,
// and system font scaling is left on so phone accessibility settings apply.

export default function App() {
  const [token, setToken] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    loadToken().then((t) => { setToken(t); setReady(true); });
  }, []);

  if (!ready) return <ActivityIndicator style={{ flex: 1 }} size="large" />;

  return (
    <SafeAreaView style={s.screen}>
      <StatusBar style="dark" />
      {token
        ? <Home token={token} onSignOut={async () => { await clearToken(); setToken(null); }} />
        : <SignIn onSignedIn={async (t) => { await saveToken(t); setToken(t); }} />}
    </SafeAreaView>
  );
}

function SignIn({ onSignedIn }: { onSignedIn: (token: string) => void }) {
  const [mobile, setMobile] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  async function sendCode() {
    setError("");
    await api("/portal/login/request-code", {
      method: "POST",
      body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile }),
    });
    setSent(true);
  }

  async function verify() {
    setError("");
    try {
      const { access_token } = await api<{ access_token: string }>("/portal/login/verify", {
        method: "POST",
        body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile, code }),
      });
      onSignedIn(access_token);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <View style={s.pad}>
      <Text style={s.brand}>MediFlow</Text>
      <Text style={s.h1}>Sign in</Text>
      {!sent ? (
        <>
          <Text style={s.label}>Your cellphone number</Text>
          <TextInput style={s.input} keyboardType="phone-pad" value={mobile} onChangeText={setMobile}
            accessibilityLabel="Cellphone number" autoComplete="tel" />
          <Button title="Send me a code" onPress={sendCode} disabled={!mobile} />
        </>
      ) : (
        <>
          <Text style={s.label}>Enter the 6-digit code we sent by SMS</Text>
          <TextInput style={s.input} keyboardType="number-pad" maxLength={6} value={code}
            onChangeText={setCode} accessibilityLabel="SMS code" autoComplete="sms-otp"
            textContentType="oneTimeCode" />
          {!!error && <Text style={s.error}>{error}</Text>}
          <Button title="Sign in" onPress={verify} disabled={code.length !== 6} />
          <Button title="Use a different number" variant="secondary" onPress={() => setSent(false)} />
        </>
      )}
    </View>
  );
}

function Home({ token, onSignOut }: { token: string; onSignOut: () => void }) {
  const [me, setMe] = useState<Patient | null>(null);
  const [family, setFamily] = useState<Patient[]>([]);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [booking, setBooking] = useState(false);

  const load = useCallback(async () => {
    try {
      const [m, f, a] = await Promise.all([
        api<Patient>("/portal/me", {}, token),
        api<Patient[]>("/portal/me/family", {}, token),
        api<Appointment[]>("/portal/appointments", {}, token),
      ]);
      setMe(m); setFamily(f); setAppts(a);
    } catch (e) {
      if ((e as { status?: number }).status === 401) onSignOut();
    }
  }, [token, onSignOut]);

  useEffect(() => { load(); }, [load]);

  const people = me ? [me, ...family] : [];
  const nameOf = (id: string) => people.find((p) => p.id === id)?.first_name ?? "";
  const upcoming = appts.filter((a) => ["booked", "confirmed"].includes(a.status));

  if (booking) {
    return <Book token={token} people={people} onDone={() => { setBooking(false); load(); }} />;
  }

  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Text style={s.brand}>MediFlow</Text>
      <Text style={s.h1}>Hello{me ? `, ${me.first_name}` : ""}</Text>

      <Text style={s.h2}>Your appointments</Text>
      {upcoming.length === 0 && <Text style={s.body}>No upcoming appointments.</Text>}
      {upcoming.map((a) => (
        <View key={a.id} style={s.card}>
          <Text style={s.body}>{a.consultation_type}{family.length ? ` · ${nameOf(a.patient_id)}` : ""}</Text>
          <Text style={s.big}>
            {new Date(a.starts_at).toLocaleString("en-ZA", {
              weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
            })}
          </Text>
          <Text style={s.body}>Check-in code: <Text style={s.code}>{a.reference}</Text></Text>
          <Button title="Cancel appointment" variant="secondary" onPress={async () => {
            await api(`/portal/appointments/${a.id}/cancel`, { method: "POST" }, token);
            load();
          }} />
        </View>
      ))}

      <Button title="Book an appointment" onPress={() => setBooking(true)} />
      <Button title="Sign out" variant="secondary" onPress={onSignOut} />
    </ScrollView>
  );
}

/** Simple slot picker. Replace with real availability from the API once
 *  practitioner calendars are added. */
function upcomingSlots(): Date[] {
  const slots: Date[] = [];
  const d = new Date();
  while (slots.length < 12) {
    d.setDate(d.getDate() + 1);
    if (d.getDay() === 0 || d.getDay() === 6) continue;
    for (const h of [9, 11, 14, 16]) {
      const slot = new Date(d);
      slot.setHours(h, 0, 0, 0);
      slots.push(slot);
    }
  }
  return slots;
}

function Book({ token, people, onDone }: { token: string; people: Patient[]; onDone: () => void }) {
  const [forId, setForId] = useState(people[0]?.id);
  const [error, setError] = useState("");

  async function book(slot: Date) {
    setError("");
    try {
      await api("/portal/appointments?source=patient_app", {
        method: "POST",
        body: JSON.stringify({ starts_at: slot.toISOString(), for_patient_id: forId }),
      }, token);
      onDone();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Text style={s.h1}>Book an appointment</Text>
      {people.length > 1 && (
        <>
          <Text style={s.label}>Who is it for?</Text>
          {people.map((p) => (
            <Button key={p.id} title={p.first_name} variant={p.id === forId ? "primary" : "secondary"}
              onPress={() => setForId(p.id)} />
          ))}
        </>
      )}
      <Text style={s.label}>Choose a time</Text>
      {upcomingSlots().map((slot) => (
        <Button key={slot.toISOString()} variant="secondary" onPress={() => book(slot)}
          title={slot.toLocaleString("en-ZA", { weekday: "short", day: "numeric", month: "short",
            hour: "2-digit", minute: "2-digit" })} />
      ))}
      {!!error && <Text style={s.error}>{error}</Text>}
      <Button title="Back" variant="secondary" onPress={onDone} />
    </ScrollView>
  );
}

function Button({ title, onPress, disabled, variant = "primary" }: {
  title: string; onPress: () => void; disabled?: boolean; variant?: "primary" | "secondary";
}) {
  return (
    <Pressable accessibilityRole="button" onPress={onPress} disabled={disabled}
      style={[s.button, variant === "secondary" && s.buttonSecondary, disabled && { opacity: 0.5 }]}>
      <Text style={[s.buttonText, variant === "secondary" && { color: "#1b1f24" }]}>{title}</Text>
    </Pressable>
  );
}

const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "#f6f7f9" },
  pad: { padding: 24, gap: 12 },
  brand: { color: "#0f6e6e", fontWeight: "700", fontSize: 18 },
  h1: { fontSize: 30, fontWeight: "700", color: "#1b1f24" },
  h2: { fontSize: 22, fontWeight: "600", marginTop: 8 },
  label: { fontSize: 18, fontWeight: "600", marginTop: 8 },
  body: { fontSize: 18, color: "#1b1f24" },
  big: { fontSize: 22, fontWeight: "600" },
  code: { fontWeight: "700", letterSpacing: 2 },
  error: { color: "#b42318", fontSize: 18 },
  input: { backgroundColor: "#fff", borderWidth: 1, borderColor: "#dde2e8", borderRadius: 8,
    padding: 14, fontSize: 22 },
  card: { backgroundColor: "#fff", borderRadius: 12, padding: 16, gap: 8, borderWidth: 1, borderColor: "#dde2e8" },
  button: { backgroundColor: "#0f6e6e", borderRadius: 10, paddingVertical: 16, alignItems: "center", minHeight: 56 },
  buttonSecondary: { backgroundColor: "#e8eef0" },
  buttonText: { color: "#fff", fontSize: 20, fontWeight: "600" },
});
