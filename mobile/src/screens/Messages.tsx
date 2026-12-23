import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ActivityIndicator, Linking, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { api, shortWhen, type PortalMessage } from "../api";
import { Button, Header, c, s } from "../ui";
import { Ask, ConversationList, OFFLINE, Thread, openConversation, type AnswerView, type ConversationDetail } from "./Conversations";

/** The screens a message can open, by what it is about. */
export type MessageView = "results" | "visits" | "home" | AnswerView;
const OPENS: Record<string, { view: MessageView; title: string }> = {
  results: { view: "results", title: "See my results" },
  visit_summary: { view: "visits", title: "See my visit" },
  follow_up: { view: "book", title: "Book the follow-up" },
  missed_visit: { view: "book", title: "Choose another time" },
  account: { view: "home", title: "See my account" },
  repeat: { view: "repeats", title: "See my repeat prescriptions" },
  appointment: { view: "home", title: "See my appointments" },
  prepare: { view: "home", title: "Get ready in the app" },
  waitlist: { view: "home", title: "See the open time" },
};

/** Everything between this family and the practice: conversations, and the notices it sent.
 *  ``tapped`` is the conversation whose notification was tapped. */
export default function Messages({ token, tapped, onOpen, onNotice, onDone }: {
  token: string; tapped: { id: string } | null; onOpen: (view: MessageView) => void; onNotice: (m: PortalMessage) => void; onDone: () => void;
}) {
  const [part, setPart] = useState<"chats" | "notices">("chats");
  const [open, setOpen] = useState<ConversationDetail | "new" | null>(null);
  const [error, setError] = useState("");
  const show = useCallback(async (id: string) => {
    setError("");
    try { setOpen(await openConversation(id, token)); setPart("chats"); }
    catch (e) {
      setError((e as { status?: number }).status === 404 ? "That conversation isn't here any more." : OFFLINE);
    }
  }, [token]);
  useEffect(() => { if (tapped) show(tapped.id); }, [tapped, show]);

  if (open === "new") return <Ask token={token} onAsked={setOpen} onBack={() => setOpen(null)} />;
  if (open) return <Thread key={open.id} token={token} first={open} onView={onOpen} onBack={() => setOpen(null)} />;
  const tabs = (
    <View style={s.row} accessibilityRole="tablist">
      {([["chats", "Conversations"], ["notices", "Notices"]] as const).map(([k, text]) => (
        <Pressable key={k} accessibilityRole="tab" accessibilityState={{ selected: part === k }}
          onPress={() => setPart(k)} style={[s.chip, part === k && s.chipOn]}>
          <Text style={[s.bold, part === k && { color: "#fff" }]}>{text}</Text>
        </Pressable>
      ))}
    </View>
  );
  return part === "notices"
    ? <Notices token={token} tabs={tabs} onNotice={onNotice} onDone={onDone} />
    : <ConversationList token={token} tabs={tabs} error={error} onOpen={show} onAsk={() => setOpen("new")} onDone={onDone} />;
}

/** Everything the practice sent this family, even when the notification was missed. */
function Notices({ token, tabs, onNotice, onDone }: {
  token: string; tabs: ReactNode; onNotice: (m: PortalMessage) => void; onDone: () => void;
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
      {tabs}
      {!!error && <Text style={s.error}>{error}</Text>}
      {messages === null && !error && <ActivityIndicator color={c.primary} />}
      {messages?.length === 0 && <Text style={s.muted}>No notices yet.</Text>}
      {messages?.map((m) => {
        const opens = OPENS[m.data.type ?? ""];
        return (
          <View key={m.id} style={[s.listItem, { borderLeftColor: c.primary, gap: 6 }]}>
            <Text style={s.bold}>{m.title}{many ? `, ${m.patient_name.split(" ")[0]}` : ""}</Text>
            <Text style={s.small}>{shortWhen(m.created_at)}</Text>
            <Text style={s.body}>
              {m.body.split(/(https?:\/\/\S+)/).map((part, i) => (i % 2
                ? <Text key={i} style={s.link} accessibilityRole="link" onPress={() => Linking.openURL(part).catch(() => {})}>{part.includes("/prepare/") ? "get ready on the website" : part.includes("/portal?") ? "open the booking page on the website" : "calendar link"}</Text>
                : part))}
            </Text>
            {!!opens && <Button title={opens.title} variant="secondary" onPress={() => onNotice(m)} />}
          </View>
        );
      })}
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}
