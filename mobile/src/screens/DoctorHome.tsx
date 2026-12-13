import { useCallback, useEffect, useState } from "react";
import { Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { API_URL, api, label, time, type Appointment, type Staff } from "../api";
import { Button, s } from "../ui";
import DoctorPatient from "./DoctorPatient";

type QueueEntry = { appointment: Appointment; patient_name: string; estimated_wait_minutes: number | null };

export default function DoctorHome({ token, onSignOut }: { token: string; onSignOut: () => void }) {
  const [me, setMe] = useState<Staff | null>(null);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [queue, setQueue] = useState<QueueEntry[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [open, setOpen] = useState<Appointment | null>(null);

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

  if (open) {
    return <DoctorPatient token={token} appointment={open} role={me?.role ?? "doctor"}
      onBack={() => { setOpen(null); load(); }} />;
  }

  const mine = appts.filter((a) => !a.practitioner_id || a.practitioner_id === me?.id);
  const done = mine.filter((a) => a.status === "completed").length;

  return (
    <ScrollView contentContainerStyle={s.pad}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => {
        setRefreshing(true); await load(); setRefreshing(false); }} />}>
      <Text style={s.brand}>MediFlow · {me ? label(me.role) : ""}</Text>
      <Text style={s.h1}>{me ? me.full_name : "Today"}</Text>
      <Text style={s.body}>{mine.length} booked today · {queue.length} waiting · {done} seen</Text>

      <Text style={s.h2}>Waiting room</Text>
      {queue.length === 0 && <Text style={s.body}>Nobody waiting.</Text>}
      {queue.map((q, i) => (
        <Pressable key={q.appointment.id} style={s.card} accessibilityRole="button"
          onPress={() => setOpen({ ...q.appointment, patient_name: q.patient_name })}>
          <Text style={s.big}>{i + 1}. {q.patient_name}</Text>
          <Text style={s.body}>{label(q.appointment.status)} · waiting about {q.estimated_wait_minutes ?? 0} min</Text>
        </Pressable>
      ))}

      <Text style={s.h2}>My appointments today</Text>
      {mine.length === 0 && <Text style={s.body}>No appointments today.</Text>}
      {mine.map((a) => (
        <Pressable key={a.id} style={s.card} accessibilityRole="button" onPress={() => setOpen(a)}>
          <Text style={s.big}>{time(a.starts_at)} · {a.patient_name}</Text>
          <Text style={s.body}>{a.consultation_type} · {label(a.status)}</Text>
        </Pressable>
      ))}

      <Button title="Sign out" variant="secondary" onPress={onSignOut} />
    </ScrollView>
  );
}
