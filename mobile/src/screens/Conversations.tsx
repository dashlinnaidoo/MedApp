import { useCallback, useEffect, useRef, useState, type ComponentRef, type ReactNode } from "react";
import { ActivityIndicator, AppState, Linking, Pressable, RefreshControl, ScrollView, Text, TextInput, View } from "react-native";
import { TIME_ZONE, api, shortWhen, time, type Patient } from "../api";
import { Button, Field, Header, Pick, c, s } from "../ui";

/*
 * Writing to the practice (see api/app/routers/conversations.py). Routine questions are
 * answered straight away with fixed answers, the rest wait for a person.
 */
type ChatMessage = { id: string; sender: "patient" | "staff" | "assistant"; sender_name: string; body: string;
  action: string | null; created_at: string };
export type Conversation = { id: string; patient_id: string; patient_name: string; topic_label: string;
  status: "open" | "closed"; waiting: boolean; unread: number; last_message_at: string; preview: string };
export type ConversationDetail = Conversation & { with_a_person: boolean; messages: ChatMessage[] };
type QuickButton = { choice: string; text: string };

/** The screens the button under an automatic reply can open. */
export type AnswerView = "home" | "book" | "results" | "repeats";
const ACTIONS: Record<string, { view: AnswerView; title: string }> = {
  book: { view: "book", title: "Book a visit" },
  visits: { view: "home", title: "See my visits" },
  statement: { view: "home", title: "See my account" },
  results: { view: "results", title: "See my results" },
  repeats: { view: "repeats", title: "Ask for a repeat" },
};
const MAX_MESSAGE = 2000;
export const OFFLINE = "We couldn't load your messages. Check your internet connection and try again.";
/** Sent with each new message, so a double tap or a retry sends it once. */
const newRequestId = () => `${Date.now()}-${Math.random().toString(36).slice(2)}`;
const reason = (e: unknown) => ((e as { status?: number }).status ? (e as Error).message
  : "We couldn't send your message. Check your internet connection and try again.");

/** Calls back now and then while the app is open, so answers show by themselves. */
function usePolling(load: () => void, seconds: number) {
  useEffect(() => {
    load();
    const t = setInterval(() => { if (AppState.currentState === "active") load(); }, seconds * 1000);
    const back = AppState.addEventListener("change", (state) => { if (state === "active") load(); });
    return () => { clearInterval(t); back.remove(); };
  }, [load, seconds]);
}

/** How many answers this family hasn't read. Looks again when the screen changes. */
export function useUnreadMessages(token: string, view: string) {
  const [unread, setUnread] = useState(0);
  const load = useCallback(() => {
    api<Conversation[]>("/portal/conversations", {}, token)
      .then((rows) => setUnread(rows.reduce((n, r) => n + r.unread, 0))).catch(() => {});
  }, [token]);
  usePolling(load, 30);
  useEffect(() => { load(); }, [load, view]);
  return unread;
}

export const openConversation = (id: string, token: string) =>
  api<ConversationDetail>(`/portal/conversations/${id}`, {}, token);

export function ConversationList({ token, tabs, onOpen, onAsk, onDone, error: openError }: {
  token: string; tabs: ReactNode; onOpen: (id: string) => void; onAsk: () => void; onDone: () => void; error: string;
}) {
  const [rows, setRows] = useState<Conversation[] | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try { setRows(await api<Conversation[]>("/portal/conversations", {}, token)); setError(""); }
    catch { setError(OFFLINE); }
  }, [token]);
  usePolling(load, 15);
  const many = new Set((rows ?? []).map((r) => r.patient_id)).size > 1;
  return (
    <ScrollView contentContainerStyle={s.pad}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => {
        setRefreshing(true); await load(); setRefreshing(false); }} />}>
      <Header title="Messages" />
      {tabs}
      <Button title="Ask the practice" onPress={onAsk} />
      {!!(openError || error) && <Text style={s.error} accessibilityRole="alert">{openError || error}</Text>}
      {rows === null && !error && <ActivityIndicator color={c.primary} />}
      {rows?.length === 0 && (
        <Text style={s.muted}>Nothing yet. Ask about opening hours, prices, a booking or anything else, without phoning.</Text>
      )}
      {rows?.map((r) => {
        const state = r.unread > 0 ? `${r.unread} new` : r.waiting ? "Waiting for an answer" : r.status === "closed" ? "Closed" : "";
        const title = `${r.topic_label}${many ? `, ${r.patient_name.split(" ")[0]}` : ""}`;
        return (
          <Pressable key={r.id} accessibilityRole="button" onPress={() => onOpen(r.id)}
            accessibilityLabel={[title, state, r.preview, shortWhen(r.last_message_at)].filter(Boolean).join(". ")}
            style={({ pressed }) => [s.listItem, { borderLeftColor: r.unread > 0 ? c.primary : c.line }, pressed && { opacity: 0.8 }]}>
            <Text style={s.bold}>{title}</Text>
            {!!state && (
              <View style={[s.pill, { backgroundColor: r.unread > 0 ? c.primary : r.waiting ? c.waitingTint : c.paper }]}>
                <Text style={[s.pillText, { color: r.unread > 0 ? "#fff" : r.waiting ? c.waiting : c.muted }]}>{state}</Text>
              </View>
            )}
            <Text style={s.body} numberOfLines={2}>{r.preview}</Text>
            <Text style={s.small}>{shortWhen(r.last_message_at)}</Text>
          </Pressable>
        );
      })}
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}

function QuickButtons({ token, busy, onPick }: { token: string; busy: boolean; onPick: (b: QuickButton) => void }) {
  const [buttons, setButtons] = useState<QuickButton[]>([]);
  useEffect(() => { api<QuickButton[]>("/portal/conversations/choices", {}, token).then(setButtons).catch(() => {}); }, [token]);
  return (
    <View style={[s.row, { flexWrap: "wrap", gap: 8 }]}>
      {buttons.map((b) => (
        <Pressable key={b.choice} accessibilityRole="button" accessibilityState={{ disabled: busy }} disabled={busy}
          onPress={() => onPick(b)} style={({ pressed }) => [s.chip, (busy || pressed) && { opacity: 0.5 }]}>
          <Text style={s.body}>{b.text}</Text>
        </Pressable>
      ))}
    </View>
  );
}

/** Makes 112, 10177 and South African phone numbers tappable. */
function WithPhones({ text }: { text: string }) {
  return <>{text.split(/(\b112\b|\b10177\b|\b0800 ?\d{3} ?\d{3}\b|(?:\+27 ?|\b0)\d{2} ?\d{3} ?\d{4}\b)/).map((part, i) => (i % 2
    ? <Text key={i} accessibilityRole="link" style={{ textDecorationLine: "underline" }}
        onPress={() => Linking.openURL(`tel:${part.replaceAll(" ", "")}`).catch(() => {})}>{part}</Text>
    : part))}</>;
}

const tooLong = (text: string) => {
  const left = MAX_MESSAGE - text.trim().length;
  return left < 0 ? `${-left} characters too long` : left < 200 ? `${left} characters left` : "";
};
const canSend = (text: string) => !!text.trim() && text.trim().length <= MAX_MESSAGE;

export function Ask({ token, onAsked, onBack, aboutId }: {
  token: string; onAsked: (d: ConversationDetail) => void; onBack: () => void; aboutId?: string;
}) {
  const [people, setPeople] = useState<Patient[]>([]);
  const [topics, setTopics] = useState<{ topic: string; label: string }[]>([]);
  const [about, setAbout] = useState("");
  const [topic, setTopic] = useState("other");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const requestId = useRef(newRequestId());
  useEffect(() => {
    Promise.all([api<Patient>("/portal/me", {}, token), api<Patient[]>("/portal/me/family", {}, token)])
      .then(([me, family]) => { setPeople([me, ...family]); setAbout(aboutId ?? me.id); }).catch(() => setError(OFFLINE));
    api<{ topic: string; label: string }[]>("/portal/conversations/topics", {}, token).then(setTopics).catch(() => {});
  }, [token, aboutId]);

  async function send(body: string, choice?: string) {
    setBusy(true); setError("");
    try {
      onAsked(await api<ConversationDetail>("/portal/conversations", { method: "POST", body: JSON.stringify({
        topic: choice ? "other" : topic, body, choice, about_id: about || null,
        request_id: choice ? `${requestId.current}-${choice}` : requestId.current }) }, token));
    } catch (e) { setError(reason(e)); setBusy(false); }
  }

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Header title="Ask the practice" />
      <Text style={s.notice}><WithPhones text="This chat isn't watched all the time. In an emergency, call 112 from a cellphone or 10177 for an ambulance." /></Text>
      {people.length > 1 && (
        <Pick label="Who is it about?" value={about} onChange={(v) => setAbout(v || about)}
          options={people.map((p, i) => ({ value: p.id, label: i === 0 ? "Me" : p.first_name }))} />
      )}
      <Text style={s.h2}>What would you like to know?</Text>
      <QuickButtons token={token} busy={busy} onPick={(b) => send(b.text, b.choice)} />
      <Text style={s.h2}>Or write to the practice</Text>
      <Pick label="What is it about?" value={topic} onChange={(v) => setTopic(v || topic)}
        options={topics.map((t) => ({ value: t.topic, label: t.label }))} />
      <Field label="Your message" multiline value={text} onChangeText={setText} hint={tooLong(text)} />
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      <Button title={busy ? "Sending…" : "Send"} disabled={busy || !canSend(text)} onPress={() => send(text)} />
      <Button title="Back" variant="quiet" onPress={onBack} />
    </ScrollView>
  );
}

/** One conversation. The box to type in stays at the bottom, above the keyboard. */
export function Thread({ token, first, onView, onBack }: {
  token: string; first: ConversationDetail; onView: (view: AnswerView) => void; onBack: () => void;
}) {
  const [conv, setConv] = useState(first);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const requestId = useRef(newRequestId());
  const log = useRef<ComponentRef<typeof ScrollView>>(null);
  // An answer that was asked for before something was sent mustn't hide what was sent.
  const turn = useRef(0);
  const load = useCallback(() => {
    const asked = turn.current;
    openConversation(first.id, token).then((r) => { if (asked === turn.current) setConv(r); }).catch(() => {});
  }, [token, first.id]);
  usePolling(load, 8);

  // Show the newest message when one arrives, but leave someone reading older ones alone otherwise.
  const last = conv.messages[conv.messages.length - 1]?.id;
  const shown = useRef<string | undefined>(undefined);
  const tall = useRef(0);
  const toNewest = () => {
    if (shown.current === last) return;
    log.current?.scrollToEnd({ animated: shown.current !== undefined });
    shown.current = last;
  };

  async function send(body: string, choice?: string) {
    setBusy(true); setError(""); turn.current += 1;
    try {
      const r = await api<ConversationDetail>(`/portal/conversations/${conv.id}/messages`, { method: "POST",
        body: JSON.stringify({ body, choice, request_id: requestId.current }) }, token);
      turn.current += 1;
      setConv(r);
      requestId.current = newRequestId();
      if (!choice) setText("");
    } catch (e) { setError(reason(e)); }
    finally { setBusy(false); }
  }

  const status = conv.waiting ? "Waiting for the practice. They answer during working hours, and we'll let you know."
    : conv.status === "closed" ? "The practice closed this conversation. Write again if you need anything else." : "";
  let day = "";
  return (
    <View style={{ flex: 1 }}>
      <View style={{ paddingHorizontal: 20, paddingTop: 12, paddingBottom: 10, borderBottomWidth: 1, borderBottomColor: c.line }}>
        <Pressable accessibilityRole="button" onPress={onBack} hitSlop={12} style={{ alignSelf: "flex-start", paddingVertical: 8 }}>
          <Text style={s.link}>Back to conversations</Text>
        </Pressable>
        <Text style={s.h3} accessibilityRole="header">{conv.topic_label}</Text>
        <Text style={s.small}>About {conv.patient_name}</Text>
      </View>
      <ScrollView ref={log} style={{ flex: 1 }} contentContainerStyle={{ padding: 16, gap: 10 }}
        keyboardShouldPersistTaps="handled" onContentSizeChange={toNewest}
        onLayout={(e) => {  // the keyboard came up: keep the newest message in sight
          const { height } = e.nativeEvent.layout;
          if (height < tall.current) log.current?.scrollToEnd({ animated: false });
          tall.current = height;
        }}>
        {conv.messages.map((m) => {
          const thisDay = new Date(m.created_at).toLocaleDateString("en-ZA", {
            weekday: "long", day: "numeric", month: "long", timeZone: TIME_ZONE });
          const newDay = thisDay !== day;
          day = thisDay;
          const mine = m.sender === "patient";
          const emergency = m.action === "emergency";
          const opens = ACTIONS[m.action ?? ""];
          return (
            <View key={m.id} style={{ gap: 10 }}>
              {newDay && <Text style={[s.small, { textAlign: "center" }]}>{thisDay}</Text>}
              <View accessibilityRole={emergency ? "alert" : undefined}
                style={{ alignSelf: mine ? "flex-end" : "flex-start", maxWidth: "88%", gap: 4, padding: 12, borderRadius: 14,
                  borderWidth: emergency ? 2 : 1, borderStyle: m.sender === "assistant" && !emergency ? "dashed" : "solid",
                  borderColor: emergency ? c.alert : c.line, backgroundColor: emergency ? c.alertTint : mine ? c.primaryTint : c.surface }}>
                <Text style={[s.small, emergency && { color: c.alert }]}>{mine ? "You" : m.sender_name}, {time(m.created_at)}</Text>
                <Text style={emergency ? [s.bold, { color: c.alert }] : s.body} selectable={!emergency}>
                  {emergency ? <WithPhones text={m.body} /> : m.body}
                </Text>
                {!!opens && <Button title={opens.title} variant="secondary" onPress={() => onView(opens.view)} />}
              </View>
            </View>
          );
        })}
        {!!status && <Text style={s.muted} accessibilityLiveRegion="polite">{status}</Text>}
        {!conv.with_a_person && !conv.waiting && (
          <QuickButtons token={token} busy={busy} onPick={(b) => send(b.text, b.choice)} />
        )}
      </ScrollView>
      <View style={{ paddingHorizontal: 16, paddingVertical: 10, gap: 8, borderTopWidth: 1, borderTopColor: c.line, backgroundColor: c.surface }}>
        <Text style={s.label}>Write a message</Text>
        <View style={[s.row, { alignItems: "flex-end" }]}>
          <TextInput accessibilityLabel="Write a message" multiline value={text} onChangeText={setText}
            style={[s.input, { flex: 1, minHeight: 54, maxHeight: 140, textAlignVertical: "top" }]} />
          <Button title={busy ? "Sending…" : "Send"} disabled={busy || !canSend(text)} onPress={() => send(text)} />
        </View>
        {!!tooLong(text) && <Text style={s.small}>{tooLong(text)}</Text>}
        {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      </View>
    </View>
  );
}
