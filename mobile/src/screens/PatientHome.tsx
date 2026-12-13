import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, Text, View } from "react-native";
import { api, type Appointment, type Patient } from "../api";
import { Button, s } from "../ui";

export default function Home({ token, onSignOut }: { token: string; onSignOut: () => void }) {
  const [me, setMe] = useState<Patient | null>(null);
  const [family, setFamily] = useState<Patient[]>([]);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [booking, setBooking] = useState(false);
  const [balance, setBalance] = useState(0);

  const load = useCallback(async () => {
    try {
      const [m, f, a] = await Promise.all([
        api<Patient>("/portal/me", {}, token),
        api<Patient[]>("/portal/me/family", {}, token),
        api<Appointment[]>("/portal/appointments", {}, token),
      ]);
      setMe(m); setFamily(f); setAppts(a);
      const st = await api<{ balance_cents: number }>("/portal/statement", {}, token);
      setBalance(st.balance_cents);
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

      <Text style={s.h2}>My account</Text>
      <View style={s.card}>
        <Text style={s.body}>Amount owing</Text>
        <Text style={s.big}>R {(balance / 100).toFixed(2)}</Text>
        <Text style={s.body}>Pay at reception by card, cash or EFT.</Text>
      </View>

      <Text style={s.h2}>Need help?</Text>
      <Text style={s.body}>Phone the practice and reception can book or change appointments for you.</Text>
      <Button title="Sign out" variant="secondary" onPress={onSignOut} />
    </ScrollView>
  );
}

type Practitioner = { id: string; full_name: string };

function nextDays(n: number): Date[] {
  const days: Date[] = [];
  const d = new Date();
  for (let i = 0; i < n; i++) {
    days.push(new Date(d.getFullYear(), d.getMonth(), d.getDate() + i));
  }
  return days;
}

const isoDay = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

function Book({ token, people, onDone }: { token: string; people: Patient[]; onDone: () => void }) {
  const [forId, setForId] = useState(people[0]?.id);
  const [doctors, setDoctors] = useState<Practitioner[]>([]);
  const [doctorId, setDoctorId] = useState<string>();
  const [day, setDay] = useState(nextDays(1)[0]);
  const [slots, setSlots] = useState<string[] | null>(null);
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
      await api("/portal/appointments?source=patient_app", {
        method: "POST",
        body: JSON.stringify({ starts_at: slot, practitioner_id: doctorId, for_patient_id: forId }),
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
      {doctors.length > 1 && (
        <>
          <Text style={s.label}>Doctor</Text>
          {doctors.map((d) => (
            <Button key={d.id} title={d.full_name} variant={d.id === doctorId ? "primary" : "secondary"}
              onPress={() => setDoctorId(d.id)} />
          ))}
        </>
      )}
      <Text style={s.label}>Day</Text>
      <ScrollView horizontal contentContainerStyle={{ gap: 8 }}>
        {nextDays(14).map((d) => (
          <Pressable key={isoDay(d)} onPress={() => setDay(d)} accessibilityRole="button"
            style={[s.dayChip, isoDay(d) === isoDay(day) && s.dayChipOn]}>
            <Text style={[s.body, isoDay(d) === isoDay(day) && { color: "#fff" }]}>
              {d.toLocaleDateString("en-ZA", { weekday: "short" })}
            </Text>
            <Text style={[s.big, isoDay(d) === isoDay(day) && { color: "#fff" }]}>{d.getDate()}</Text>
          </Pressable>
        ))}
      </ScrollView>
      <Text style={s.label}>Time</Text>
      {slots === null && <ActivityIndicator />}
      {slots?.length === 0 && <Text style={s.body}>No open times on this day. Try another day.</Text>}
      {slots?.map((slot) => (
        <Button key={slot} variant="secondary" onPress={() => book(slot)}
          title={new Date(slot).toLocaleTimeString("en-ZA", { hour: "2-digit", minute: "2-digit" })} />
      ))}
      {!!error && <Text style={s.error}>{error}</Text>}
      <Button title="Back" variant="secondary" onPress={onDone} />
    </ScrollView>
  );
}
