import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, RefreshControl, ScrollView, Text, View } from "react-native";
import { TIME_ZONE, api } from "../api";
import { repeatsLeft, type MyRepeat, type RepeatMedicine } from "../afterVisit";
import { Button, Field, Header, Section, c, s } from "../ui";

const day = (iso: string) => new Date(iso).toLocaleDateString("en-ZA", { day: "numeric", month: "long", year: "numeric", timeZone: TIME_ZONE });
const STATUS: Record<MyRepeat["status"], { text: string; fg: string; bg: string }> = {
  requested: { text: "Waiting for the doctor", fg: c.waiting, bg: c.waitingTint },
  approved: { text: "Ready", fg: c.done, bg: c.doneTint },
  declined: { text: "Not repeated", fg: c.alert, bg: c.alertTint },
  visit: { text: "Please book a visit", fg: c.waiting, bg: c.waitingTint },
};
const Status = ({ of }: { of: MyRepeat["status"] }) => (
  <View style={[s.pill, { backgroundColor: STATUS[of].bg }]}><Text style={[s.pillText, { color: STATUS[of].fg }]}>{STATUS[of].text}</Text></View>
);

/** Ask for more of a medicine without phoning. A doctor looks at every request. */
export default function Repeats({ token, onOpenVisit, onBook, onDone }: {
  token: string; onOpenVisit: (id: string) => void; onBook: () => void; onDone: () => void;
}) {
  const [data, setData] = useState<{ medicines: RepeatMedicine[]; requests: MyRepeat[] } | null>(null);
  const [asking, setAsking] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [sent, setSent] = useState("");
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try { setData(await api("/portal/repeats", {}, token)); setError(""); }
    catch (e) { setError((e as { status?: number }).status ? (e as Error).message : "We couldn't load your medicines. Check your internet connection and try again."); }
  }, [token]);
  useEffect(() => { load(); }, [load]);

  async function ask(m: RepeatMedicine) {
    setBusy(true); setError(""); setSent("");
    try {
      await api("/portal/repeats", { method: "POST", body: JSON.stringify({ visit_id: m.visit_id, medicine: m.medicine, note: note.slice(0, 500) }) }, token);
      setSent(`We asked the doctor for more ${m.medicine}. We'll let you know when there is an answer.`);
      setAsking(""); setNote(""); load();
    } catch (e) { setError((e as { status?: number }).status ? (e as Error).message : "We couldn't send this. Check your internet connection and try again."); }
    finally { setBusy(false); }
  }

  const many = new Set((data?.medicines ?? []).map((m) => m.patient_id)).size > 1;
  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled"
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => { setRefreshing(true); await load(); setRefreshing(false); }} />}>
      <Header title="Repeat prescriptions" subtitle="Your medicines of the past year. A doctor looks at every request, usually within a working day." />
      <Text style={s.notice}>If you feel worse, please book a visit instead.</Text>
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      {!!sent && <Text style={[s.bold, { color: c.done }]} accessibilityLiveRegion="polite">{sent}</Text>}
      {!data && !error && <ActivityIndicator color={c.primary} />}
      {data?.medicines.length === 0 && <Text style={s.muted}>Nothing here yet. Medicines the doctor prescribes for you appear after the visit.</Text>}
      {data?.medicines.map((m) => {
        const key = m.visit_id + m.medicine;
        return (
          <Section key={key}>
            <Text style={s.bold}>{m.line}</Text>
            <Text style={s.muted}>{many ? `For ${m.patient_name}. ` : ""}{m.doctor_name}, {day(m.prescribed_on)}. {repeatsLeft(m.repeats_left)}.</Text>
            {m.asked ? <Status of="requested" /> : asking !== key ? (
              <Button title="Ask for more" variant="secondary" onPress={() => { setAsking(key); setNote(""); setSent(""); }} />
            ) : (<>
              {m.repeats_left === 0 && <Text style={s.notice}>No repeats are left, so the doctor may ask to see you first.</Text>}
              <Field label="Anything the doctor should know? (optional)" multiline maxLength={500} value={note} onChangeText={setNote} placeholder="I have five days of tablets left." />
              <Button title={busy ? "Sending…" : "Send to the doctor"} disabled={busy} onPress={() => ask(m)} />
              <Button title="Cancel" variant="quiet" onPress={() => setAsking("")} />
            </>)}
          </Section>
        );
      })}
      {!!data?.requests.length && <Text style={s.h2}>What you asked for</Text>}
      {data?.requests.map((r) => (
        <Section key={r.id}>
          <Text style={s.bold}>{r.medicine}{many ? `, ${r.patient_name.split(" ")[0]}` : ""}</Text>
          <Text style={s.muted}>Asked on {day(r.asked_at)}{r.decided_at ? `, answered on ${day(r.decided_at)}` : ""}</Text>
          <Status of={r.status} />
          {!!r.message && <Text style={s.body}>The doctor says: {r.message}</Text>}
          {!!r.new_visit_id && <Button title="See the prescription" variant="secondary" onPress={() => onOpenVisit(r.new_visit_id!)} />}
          {r.status === "visit" && <Button title="Book a visit" onPress={onBook} />}
        </Section>
      ))}
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}
