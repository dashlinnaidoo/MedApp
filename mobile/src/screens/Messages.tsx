import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Linking, RefreshControl, ScrollView, Text, View } from "react-native";
import { api, shortWhen, type PortalMessage } from "../api";
import { Button, Header, c, s } from "../ui";

/** The screens a message can open, by what it is about. */
export type MessageView = "results" | "visits" | "home";
const OPENS: Record<string, { view: MessageView; title: string }> = {
  results: { view: "results", title: "See my results" },
  visit_summary: { view: "visits", title: "See my visit summary" },
  appointment: { view: "home", title: "See my appointments" },
  prepare: { view: "home", title: "Get ready in the app" },
  waitlist: { view: "home", title: "See the open time" },
};

/** Everything the practice sent this family, even when the notification was missed. */
export default function Messages({ token, onOpen, onDone }: {
  token: string; onOpen: (view: MessageView) => void; onDone: () => void;
}) {
  const [messages, setMessages] = useState<PortalMessage[] | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try { setMessages(await api<PortalMessage[]>("/portal/notifications", {}, token)); setError(""); }
    catch { setError("We couldn't load your messages. Check your internet connection and try again."); }
  }, [token]);
  useEffect(() => { load(); }, [load]);
  const many = new Set((messages ?? []).map((m) => m.patient_id)).size > 1;

  return (
    <ScrollView contentContainerStyle={s.pad}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => {
        setRefreshing(true); await load(); setRefreshing(false); }} />}>
      <Header title="Messages" subtitle="Reminders and news from your practice." />
      {!!error && <Text style={s.error}>{error}</Text>}
      {messages === null && !error && <ActivityIndicator color={c.primary} />}
      {messages?.length === 0 && <Text style={s.muted}>No messages yet.</Text>}
      {messages?.map((m) => {
        const opens = OPENS[m.data.type ?? ""];
        return (
          <View key={m.id} style={[s.listItem, { borderLeftColor: c.primary, gap: 6 }]}>
            <Text style={s.bold}>{m.title}{many ? `, ${m.patient_name.split(" ")[0]}` : ""}</Text>
            <Text style={s.small}>{shortWhen(m.created_at)}</Text>
            <Text style={s.body}>
              {m.body.split(/(https?:\/\/\S+)/).map((part, i) => (i % 2
                ? <Text key={i} style={s.link} accessibilityRole="link" onPress={() => Linking.openURL(part).catch(() => {})}>{part.includes("/prepare/") ? "get ready on the website" : "calendar link"}</Text>
                : part))}
            </Text>
            {!!opens && <Button title={opens.title} variant="secondary" onPress={() => onOpen(opens.view)} />}
          </View>
        );
      })}
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}
