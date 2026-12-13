import { useCallback, useEffect, useState } from "react";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { API_URL, api, time, type Appointment, type Staff } from "../api";
import { Button, Header, STATUS, StatusPill, c, s } from "../ui";
import Consultation from "./Consultation";
import DoctorPatient from "./DoctorPatient";

type QueueEntry = { appointment: Appointment; patient_name: string; estimated_wait_minutes: number | null };
type Open = { kind: "patient" | "consult"; appt: Appointment } | null;

export default function DoctorHome({ token, onSignOut }: { token: string; onSignOut: () => void }) {
  const [me, setMe] = useState<Staff | null>(null);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [queue, setQueue] = useState<QueueEntry[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [open, setOpen] = useState<Open>(null);

  const load = useCallback(async () => {
    try {
      const [m, a, q] = await Promise.all([
        api<Staff>("/auth/me", {}, token),
        api<Appointment[]>("/appointments", {}, token),
        api<QueueEntry[]>("/appointments/queue", {}, token),
      ]);
      setMe(m); setAppts(a); setQueue(q);
    } catch (e) {
      // Staff sessions time out after 30 minutes for security.
      if ((e as { status?: number }).status === 401) onSignOut();
    }
  }, [token, onSignOut]);

  useEffect(() => {
    load();
    // Live waiting-room updates, same as the reception screen.
    const ws = new WebSocket(`${API_URL.replace(/^http/, "ws")}/ws/queue?token=${token}`);
    ws.onmessage = () => load();
    const ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25_000);
    return () => { clearInterval(ping); ws.close(); };
  }, [load, token]);

  const back = () => { setOpen(null); load(); };
  if (open?.kind === "consult") return <Consultation token={token} appointment={open.appt} role={me?.role ?? "doctor"} onBack={back} />;
  if (open?.kind === "patient") {
    return <DoctorPatient token={token} appointment={open.appt} role={me?.role ?? "doctor"} onBack={back}
      onConsult={() => setOpen({ kind: "consult", appt: open.appt })} />;
  }

  const isNurse = me?.role === "nurse";
  const mine = isNurse ? appts : appts.filter((a) => !a.practitioner_id || a.practitioner_id === me?.id);
  const count = (...st: string[]) => mine.filter((a) => st.includes(a.status)).length;
  const flow: [string, number][] = [
    ["Booked", count("booked", "confirmed")],
    ["Waiting", count("checked_in")],
    ["With nurse", count("with_nurse")],
    ["With doctor", count("with_doctor")],
    ["Seen", count("completed")],
  ];

  return (
    <ScrollView contentContainerStyle={s.pad}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => {
        setRefreshing(true); await load(); setRefreshing(false); }} />}>
      <Header eyebrow={isNurse ? "Nursing" : "Consulting"} title={me?.full_name ?? "Today"}
        subtitle={new Date().toLocaleDateString("en-ZA", { weekday: "long", day: "numeric", month: "long" })} />

      {/* Patient flow through the practice today: a real sequence, so it reads left to right. */}
      <View style={[s.row, { gap: 0, borderRadius: 14, overflow: "hidden", borderWidth: 1, borderColor: c.line }]}>
        {flow.map(([label, n], i) => (
          <View key={label} style={{ flex: 1, paddingVertical: 10, alignItems: "center", backgroundColor: c.surface,
            borderLeftWidth: i ? 1 : 0, borderLeftColor: c.line }}>
            <Text style={[s.big, { color: n ? c.ink : c.line }]}>{n}</Text>
            <Text style={[s.small, { fontSize: 12 }]}>{label}</Text>
          </View>
        ))}
      </View>

      <Text style={s.h2}>Waiting room</Text>
      {queue.length === 0 && <Text style={s.muted}>Nobody is waiting. New arrivals appear here by themselves.</Text>}
      {queue.map((q, i) => (
        <Pressable key={q.appointment.id} accessibilityRole="button"
          onPress={() => setOpen({ kind: "patient", appt: { ...q.appointment, patient_name: q.patient_name } })}
          style={[s.listItem, { borderLeftColor: STATUS[q.appointment.status]?.fg ?? c.line }]}>
          <View style={[s.row, { justifyContent: "space-between" }]}>
            <Text style={s.bold}>{i + 1}. {q.patient_name}</Text>
            <StatusPill status={q.appointment.status} />
          </View>
          <Text style={s.muted}>Booked {time(q.appointment.starts_at)}, waiting about {q.estimated_wait_minutes ?? 0} min</Text>
        </Pressable>
      ))}

      <Text style={s.h2}>{isNurse ? "Today's appointments" : "My appointments today"}</Text>
      {mine.length === 0 && <Text style={s.muted}>No appointments today.</Text>}
      {mine.map((a) => (
        <Pressable key={a.id} accessibilityRole="button" onPress={() => setOpen({ kind: "patient", appt: a })}
          style={[s.listItem, { borderLeftColor: STATUS[a.status]?.fg ?? c.line }]}>
          <View style={[s.row, { justifyContent: "space-between" }]}>
            <Text style={s.bold}>{time(a.starts_at)}  {a.patient_name}</Text>
            <StatusPill status={a.status} />
          </View>
          <Text style={s.muted}>{a.consultation_type}</Text>
        </Pressable>
      ))}

      <Button title="Sign out" variant="quiet" onPress={onSignOut} />
    </ScrollView>
  );
}
