import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { api, shortWhen, type Task } from "../api";
import { Button, Field, Header, c, s } from "../ui";

const TONE: Record<Task["priority"], string> = { urgent: c.alert, high: c.waiting, normal: c.primary, low: c.line };

/** The signed-in doctor's or nurse's own work, most pressing first. */
export default function Tasks({ token, onBack, onPatient, changed }: {
  token: string; onBack: () => void; onPatient: (t: Task) => void;
  /** Goes up when the practice's screens hear of a change, so this list stays live. */
  changed: number;
}) {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try { setTasks(await api<Task[]>("/tasks?mine=true", {}, token)); }
    catch (e) { setError((e as Error).message); }
  }, [token]);
  useEffect(() => { load(); }, [load, changed]);

  async function act(t: Task, action: "done" | "start") {
    setBusy(true); setError("");
    try {
      await api(`/tasks/${t.id}/${action}`, { method: "POST", body: JSON.stringify(action === "done" ? { outcome: note } : {}) }, token);
      if (action === "done") { setOpen(null); setNote(""); }
      await load();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled"
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => {
        setRefreshing(true); await load(); setRefreshing(false); }} />}>
      <Header title="My tasks" subtitle="Yours, and those anyone in your role can do. Many close by themselves when the work is done." />
      {!!error && !open && <Text style={s.error}>{error}</Text>}
      {tasks === null && !error && <ActivityIndicator color={c.primary} />}
      {tasks?.length === 0 && <Text style={s.muted}>Nothing is waiting for you.</Text>}
      {tasks?.map((t) => {
        const isOpen = open === t.id;
        const flags = [t.priority === "urgent" ? "Urgent" : t.priority === "high" ? "High priority" : "",
          t.overdue ? "Overdue" : ""].filter(Boolean).join(", ");
        return (
          <View key={t.id} style={[s.listItem, { borderLeftColor: TONE[t.priority], gap: 8 }]}>
            <Pressable accessibilityRole="button" accessibilityState={{ expanded: isOpen }}
              onPress={() => { setError(""); setNote(""); setOpen(isOpen ? null : t.id); }}>
              <Text style={s.small}>{t.kind_label}</Text>
              <Text style={s.bold}>{t.title}</Text>
              {!!flags && <Text style={[s.bold, { color: t.priority === "urgent" || t.overdue ? c.alert : c.waiting }]}>{flags}</Text>}
              <Text style={s.muted}>
                {t.assigned_to_name ? `With ${t.assigned_to_name}` : "Nobody has it yet"}{t.due_at ? `. Due ${shortWhen(t.due_at)}` : ""}
              </Text>
            </Pressable>
            {isOpen && (
              <View style={{ gap: 10 }}>
                {!!t.detail && <Text style={s.body}>{t.detail}</Text>}
                {!!t.completion_criteria && <Text style={s.small}>Finished when: {t.completion_criteria}</Text>}
                {!!t.patient_id && <Button title={`Open ${t.patient_name}`} variant="secondary" onPress={() => onPatient(t)} />}
                <Field label={t.needs_outcome ? "What was done?" : "What was done? (optional)"} value={note}
                  onChangeText={setNote} multiline maxLength={300} />
                {!!error && <Text style={s.error}>{error}</Text>}
                <Button title="Done" disabled={busy} onPress={() => act(t, "done")} />
                {t.status === "open" && <Button title="I'm busy with it" variant="quiet" disabled={busy} onPress={() => act(t, "start")} />}
              </View>
            )}
          </View>
        );
      })}
      <Button title="Back" variant="quiet" onPress={onBack} />
    </ScrollView>
  );
}
