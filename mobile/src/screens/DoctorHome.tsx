import { useCallback, useEffect, useRef, useState } from "react";
import { Linking, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { API_URL, CLINICAL, WEB_URL, api, time, type Appointment, type Staff, type StaffResult } from "../api";
import { Button, Header, STATUS, StatusPill, c, s } from "../ui";
import Consultation from "./Consultation";
import DoctorPatient from "./DoctorPatient";
import MyCalendar from "./MyCalendar";
import Tasks from "./Tasks";
import type { QueueRow } from "../visitFlow";
import TwoStepSetup from "./TwoStepSetup";

type Open = { kind: "patient" | "consult"; appt: Appointment } | null;

export default function DoctorHome({ token, onSignOut, onToken }: {
  token: string; onSignOut: () => void; onToken: (token: string) => void;
}) {
  const [me, setMe] = useState<Staff | null>(null);
  const [appts, setAppts] = useState<Appointment[]>([]);
  const [queue, setQueue] = useState<QueueRow[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [open, setOpen] = useState<Open>(null);
  const writing = useRef(false);
  writing.current = open?.kind === "consult";
  const [toReview, setToReview] = useState<StaffResult[]>([]);
  const [calendar, setCalendar] = useState(false);
  const [toMove, setToMove] = useState(0);
  const [callError, setCallError] = useState("");
  const [tasksOpen, setTasksOpen] = useState(false);
  const [toDo, setToDo] = useState(0);
  const [changed, setChanged] = useState(0);

  const load = useCallback(async () => {
    try {
      const m = await api<Staff>("/auth/me", {}, token);
      setMe(m);
      // Billing staff don't work from the day list; they get a link to billing instead.
      if (m.role === "billing_admin" || m.must_set_up_mfa) return;
      const [a, q] = await Promise.all([
        api<Appointment[]>("/appointments", {}, token),
        api<QueueRow[]>("/appointments/queue", {}, token),
      ]);
      setAppts(a); setQueue(q);
      if (m.role === "doctor") api<Appointment[]>("/appointments/to-move", {}, token).then((r) => setToMove(r.length)).catch(() => {});
      if (CLINICAL.includes(m.role)) {
        api<{ mine: number }>("/tasks/summary", {}, token).then((r) => setToDo(r.mine)).catch(() => {});
        api<StaffResult[]>("/results/unreviewed", {}, token).then(setToReview).catch(() => {});
      }
    } catch (e) {
      // Staff sessions time out after 30 minutes for security.
      // Not while notes are open: that screen asks for the password again, so nothing typed is lost.
      if ((e as { status?: number }).status === 401 && !writing.current) onSignOut();
    }
  }, [token, onSignOut]);

  useEffect(() => {
    load();
    // Live waiting-room updates, same as the reception screen.
    const ws = new WebSocket(`${API_URL.replace(/^http/, "ws")}/ws/queue?token=${token}`);
    ws.onmessage = () => { load(); setChanged((n) => n + 1); };
    const ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25_000);
    return () => { clearInterval(ping); ws.close(); };
  }, [load, token]);

  if (me?.must_set_up_mfa) return <TwoStepSetup token={token} onDone={onToken} onSignOut={onSignOut} />;

  const back = () => { writing.current = false; setOpen(null); load(); };
  if (open?.kind === "consult") return <Consultation token={token} appointment={open.appt} role={me?.role ?? "doctor"} email={me?.email ?? ""}
    changed={changed} onToken={onToken} onBack={back} />;
  if (open?.kind === "patient") {
    return <DoctorPatient token={token} appointment={open.appt} role={me?.role ?? "doctor"} onBack={back}
      onConsult={() => setOpen({ kind: "consult", appt: open.appt })} />;
  }

  if (tasksOpen) {
    return <Tasks token={token} changed={changed} onBack={() => { setTasksOpen(false); load(); }}
      onPatient={(t) => setOpen({ kind: "patient", appt: { id: "", patient_id: t.patient_id!, practitioner_id: null,
        starts_at: t.due_at ?? new Date().toISOString(), consultation_type: t.title, status: "results", reference: "", patient_name: t.patient_name } })} />;
  }

  if (calendar && me) return <MyCalendar token={token} staffId={me.id} onBack={() => { setCalendar(false); load(); }} />;

  const role = me?.role ?? "";
  const isNurse = role === "nurse";
  const isDoctor = role === "doctor";
  const isClinical = CLINICAL.includes(role);
  async function call(a: Appointment) {
    try { await api(`/appointments/${a.id}/call`, { method: "POST", body: JSON.stringify({}) }, token); }
    catch (e) { setCallError((e as Error).message); }
    load();
  }
  const openWeb = (path = "") => Linking.openURL(`${WEB_URL}${path}`).catch(() => {});

  if (role === "billing_admin") {
    return (
      <ScrollView contentContainerStyle={s.pad}>
        <Header eyebrow="Billing" title={me?.full_name ?? ""} />
        <Text style={s.body}>Invoices, payments, claims and cash-up are in the practice website, which works on this phone too.</Text>
        <Button title="Open billing" onPress={() => openWeb("/billing")} />
        <Text style={s.small}>{WEB_URL}/billing</Text>
        <Button title="Sign out" variant="quiet" onPress={onSignOut} />
      </ScrollView>
    );
  }

  const mine = isDoctor ? appts.filter((a) => !a.practitioner_id || a.practitioner_id === me?.id) : appts;
  const count = (...st: string[]) => mine.filter((a) => st.includes(a.status)).length;
  const flow: [string, number][] = [
    ["Booked", count("booked", "confirmed")],
    ["Waiting", count("checked_in")],
    ["With nurse", count("with_nurse")],
    ["For doctor", count("ready_for_doctor")],
    ["With doctor", count("with_doctor")],
    ["Seen", count("completed")],
  ];

  return (
    <ScrollView contentContainerStyle={s.pad}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => {
        setRefreshing(true); await load(); setRefreshing(false); }} />}>
      <Header eyebrow={isNurse ? "Nursing" : isDoctor ? "Consulting" : role === "receptionist" ? "Reception" : "Practice"} title={me?.full_name ?? "Today"}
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

      {/* Someone called in leaves the waiting room, so keep them one tap away. */}
      {isDoctor && mine.filter((a) => a.status === "with_doctor").map((a) => (
        <View key={a.id} style={[s.listItem, { borderLeftColor: c.withClinician, gap: 8 }]}>
          <Text style={s.small}>With you now</Text>
          <Text style={s.big}>{a.patient_name}</Text>
          <Button title="Open consultation" onPress={() => setOpen({ kind: "consult", appt: a })} />
        </View>
      ))}

      {isClinical && (
        <Button title={toDo ? `My tasks (${toDo})` : "My tasks"} variant={toDo ? "primary" : "secondary"} onPress={() => setTasksOpen(true)} />
      )}

      {isClinical && toReview.length > 0 && (
        <>
          <Text style={s.h2}>Results to review</Text>
          {toReview.map((r) => (
            <Pressable key={r.id} accessibilityRole="button"
              onPress={() => setOpen({ kind: "patient", appt: { id: "", patient_id: r.patient_id, practitioner_id: null,
                starts_at: r.taken_on, consultation_type: r.title, status: "results", reference: "", patient_name: r.patient_name } })}
              style={[s.listItem, { borderLeftColor: r.finding === "urgent" ? c.alert : r.finding === "abnormal" ? c.waiting : c.done }]}>
              <Text style={s.bold}>{r.patient_name}</Text>
              <Text style={s.muted}>{r.title}, {new Date(r.taken_on).toLocaleDateString("en-ZA", { day: "numeric", month: "short" })}
                {r.finding !== "normal" ? ` (${r.finding})` : ""}</Text>
            </Pressable>
          ))}
        </>
      )}

      <Text style={s.h2}>Waiting room</Text>
      {queue.length === 0 && <Text style={s.muted}>Nobody is waiting. New arrivals appear here by themselves.</Text>}
      {!!callError && <Text style={s.error}>{callError}</Text>}
      {queue.map((q) => {
        const appt = { ...q.appointment, patient_name: q.patient_name };
        const canCall = isNurse ? appt.status === "checked_in"
          : isDoctor && ["checked_in", "ready_for_doctor"].includes(appt.status);
        return (
          <View key={appt.id} style={[s.listItem, { borderLeftColor: STATUS[appt.status]?.fg ?? c.line, gap: 8 }]}>
            <Pressable accessibilityRole="button" onPress={() => setOpen({ kind: "patient", appt })}>
              <View style={[s.row, { justifyContent: "space-between", flexWrap: "wrap" }]}>
                <Text style={[s.bold, { flexShrink: 1 }]}>{q.place}. {q.patient_name}</Text>
                <StatusPill status={appt.status} />
              </View>
              {!!appt.practitioner_name && <Text style={s.muted}>For {appt.practitioner_name}</Text>}
              <Text style={s.muted}>Booked {time(appt.starts_at)}, {q.estimated_wait_minutes ? `about ${q.estimated_wait_minutes} min to wait` : "can be seen now"}</Text>
              {!!appt.nurse_prep && <Text style={s.body}>Have ready: {appt.nurse_prep}</Text>}
              {!!appt.holding_up && <Text style={[s.bold, { color: c.waiting }]}>{appt.holding_up}</Text>}
            </Pressable>
            {isClinical && (
              <View style={[s.row, { flexWrap: "wrap" }]}>
                {canCall && <View style={{ flex: 1, minWidth: 130 }}><Button title="Call in" onPress={() => { setCallError(""); call(appt); }} /></View>}
                <View style={{ flex: 1, minWidth: 130 }}>
                  <Button title={isNurse ? "Take vitals" : "Consult"} variant={canCall ? "secondary" : "primary"}
                    onPress={() => setOpen({ kind: "consult", appt })} />
                </View>
              </View>
            )}
          </View>
        );
      })}

      <Text style={s.h2}>{isDoctor ? "My appointments today" : "Today's appointments"}</Text>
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

      {isDoctor && (<>
        <Text style={s.h2}>My calendar</Text>
        {toMove > 0 && <Text style={s.notice}>{toMove} patient{toMove > 1 ? "s are" : " is"} still booked at a time you are off.</Text>}
        <Button title="Days off and working days" variant="secondary" onPress={() => setCalendar(true)} />
      </>)}

      <Button title="Open the practice website" variant="secondary" onPress={() => openWeb(isClinical ? "/results" : "/reception")} />
      <Text style={s.small}>Booking, registering patients{isClinical ? ", adding results" : ""} and billing are all there, and work on a phone.</Text>
      <Button title="Sign out" variant="quiet" onPress={onSignOut} />
    </ScrollView>
  );
}
