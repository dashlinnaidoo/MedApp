"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ChatLog, Composer } from "../Chat";
import { api, formatWhen, type Patient } from "@/lib/api";
import { newRequestId, type ChatMessage, type MyConversation, type MyConversationDetail, type QuickButton, type Topic } from "@/lib/messages";

export type OpensTab = "home" | "book" | "results" | "repeats";
/** What the button under an automatic reply opens. */
const ACTIONS: Record<string, { tab: OpensTab; text: string }> = {
  book: { tab: "book", text: "Book a visit" },
  visits: { tab: "home", text: "See my visits" },
  statement: { tab: "home", text: "See my account" },
  results: { tab: "results", text: "See my results" },
  repeats: { tab: "repeats", text: "Ask for a repeat" },
};
const OFFLINE = "We couldn't load your messages. Check your internet connection and try again.";

/** Calls back now and then while the page is being looked at, so answers show by themselves. */
function usePolling(load: () => void, seconds: number) {
  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, seconds * 1000);
    return () => clearInterval(t);
  }, [load, seconds]);
}

/** How many answers this family hasn't read, for the Messages tab. */
export function useUnreadMessages(token: string | null, tab: string) {
  const [unread, setUnread] = useState(0);
  const load = useCallback(() => {
    if (!token) return;
    api<MyConversation[]>("/portal/conversations", {}, token)
      .then((rows) => setUnread(rows.reduce((n, c) => n + c.unread, 0))).catch(() => {});
  }, [token]);
  usePolling(load, 30);
  useEffect(() => { load(); }, [load, tab]);
  return unread;
}

/** Everything between the family and the practice: conversations, and the notices it sent. */
export default function PortalMessages({ token, onOpen, notices, start = null }: {
  token: string; onOpen: (tab: OpensTab) => void; notices: ReactNode; start?: MyConversationDetail | null;
}) {
  const [part, setPart] = useState<"chats" | "notices">("chats");
  const [open, setOpen] = useState<MyConversationDetail | "new" | null>(start);
  return (
    <>
      <div className="chips" role="group" aria-label="Messages" style={{ marginBottom: "1rem" }}>
        <button aria-pressed={part === "chats"} onClick={() => { setPart("chats"); setOpen(null); }}>Conversations</button>
        <button aria-pressed={part === "notices"} onClick={() => setPart("notices")}>Notices</button>
      </div>
      {part === "notices" ? notices
        : open === null ? <List token={token} onOpen={setOpen} />
        : open === "new" ? <Ask token={token} onAsked={setOpen} onBack={() => setOpen(null)} />
        : <Thread key={open.id} token={token} first={open} onOpen={onOpen} onBack={() => setOpen(null)} />}
    </>
  );
}

function List({ token, onOpen }: { token: string; onOpen: (c: MyConversationDetail | "new") => void }) {
  const [rows, setRows] = useState<MyConversation[] | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    api<MyConversation[]>("/portal/conversations", {}, token).then((r) => { setRows(r); setError(""); }).catch(() => setError(OFFLINE));
  }, [token]);
  usePolling(load, 15);
  async function open(id: string) {
    try { onOpen(await api<MyConversationDetail>(`/portal/conversations/${id}`, {}, token)); }
    catch { setError(OFFLINE); }
  }
  const many = new Set((rows ?? []).map((c) => c.patient_id)).size > 1;
  return (
    <section className="card">
      <div className="page-head">
        <h2>Conversations with the practice</h2>
        <button onClick={() => onOpen("new")}>Ask the practice</button>
      </div>
      {error && <p className="alert" role="alert">{error}</p>}
      {!rows && !error && <p className="muted">Loading…</p>}
      {rows?.length === 0 && <p className="muted">Nothing yet. Ask about opening hours, prices, a booking or anything else, without phoning.</p>}
      {rows?.map((c) => (
        <button key={c.id} className="chat-row" onClick={() => open(c.id)}>
          <span className="top"><strong>{c.topic_label}{many && `, ${c.patient_name.split(" ")[0]}`}</strong>
            {c.unread > 0 && <span className="pill s-new">{c.unread} new</span>}
            {c.unread === 0 && c.waiting && <span className="pill s-pending">Waiting for an answer</span>}
            {c.status === "closed" && <span className="pill">Closed</span>}</span>
          <span className="preview">{c.preview}</span>
          <span className="muted">{formatWhen(c.last_message_at)}</span>
        </button>
      ))}
    </section>
  );
}

function QuickButtons({ token, busy, onPick }: { token: string; busy: boolean; onPick: (b: QuickButton) => void }) {
  const [buttons, setButtons] = useState<QuickButton[]>([]);
  useEffect(() => { api<QuickButton[]>("/portal/conversations/choices", {}, token).then(setButtons).catch(() => {}); }, [token]);
  return (
    <div className="chips" role="group" aria-label="Quick questions">
      {buttons.map((b) => <button key={b.choice} type="button" disabled={busy} onClick={() => onPick(b)}>{b.text}</button>)}
    </div>
  );
}

export function Ask({ token, onAsked, onBack, aboutId, back = "Back to conversations" }: {
  token: string; onAsked: (c: MyConversationDetail) => void; onBack: () => void; aboutId?: string; back?: string;
}) {
  const [people, setPeople] = useState<Patient[]>([]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [about, setAbout] = useState("");
  const [topic, setTopic] = useState("other");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const requestId = useRef(newRequestId());
  useEffect(() => {
    Promise.all([api<Patient>("/portal/me", {}, token), api<Patient[]>("/portal/me/family", {}, token)])
      .then(([me, family]) => { setPeople([me, ...family]); setAbout(aboutId ?? me.id); }).catch(() => setError(OFFLINE));
    api<Topic[]>("/portal/conversations/topics", {}, token).then(setTopics).catch(() => {});
  }, [token, aboutId]);

  async function send(body: string, choice?: string) {
    setBusy(true); setError("");
    try {
      onAsked(await api<MyConversationDetail>("/portal/conversations", { method: "POST", body: JSON.stringify({
        topic: choice ? "other" : topic, body, choice, about_id: about || null,
        request_id: choice ? `${requestId.current}-${choice}` : requestId.current }) }, token));
    } catch (e) { setError((e as Error).message); setBusy(false); }
  }

  return (
    <section className="card">
      <button className="small secondary" onClick={onBack}>{back}</button>
      <h2 style={{ marginTop: "1rem" }}>What would you like to know?</h2>
      <QuickButtons token={token} busy={busy} onPick={(b) => send(b.text, b.choice)} />
      <h2 style={{ marginTop: "1.5rem" }}>Or write to the practice</h2>
      <p className="notice">This chat isn&apos;t watched all the time. In an emergency, call <a href="tel:112">112</a> from a cellphone
        or <a href="tel:10177">10177</a> for an ambulance.</p>
      {people.length > 1 && (<>
        <label htmlFor="ask-about">Who is it about?</label>
        <select id="ask-about" value={about} onChange={(e) => setAbout(e.target.value)}>
          {people.map((p, i) => <option key={p.id} value={p.id}>{i === 0 ? "Me" : `${p.first_name} ${p.last_name}`}</option>)}
        </select>
      </>)}
      <label htmlFor="ask-topic">What is it about?</label>
      <select id="ask-topic" value={topic} onChange={(e) => setTopic(e.target.value)}>
        {topics.map((t) => <option key={t.topic} value={t.topic}>{t.label}</option>)}
      </select>
      <Composer id="ask-text" label="Your message" value={text} onChange={setText} onSend={() => send(text)} busy={busy} error={error} />
    </section>
  );
}

function Thread({ token, first, onOpen, onBack }: {
  token: string; first: MyConversationDetail; onOpen: (tab: OpensTab) => void; onBack: () => void;
}) {
  const [c, setC] = useState(first);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const requestId = useRef(newRequestId());
  // An answer that was asked for before something was sent mustn't hide what was sent.
  const turn = useRef(0);
  const load = useCallback(() => {
    const asked = turn.current;
    api<MyConversationDetail>(`/portal/conversations/${first.id}`, {}, token)
      .then((r) => { if (asked === turn.current) setC(r); }).catch(() => {});
  }, [token, first.id]);
  usePolling(load, 8);

  async function send(body: string, choice?: string) {
    setBusy(true); setError(""); turn.current += 1;
    try {
      const r = await api<MyConversationDetail>(`/portal/conversations/${c.id}/messages`, { method: "POST",
        body: JSON.stringify({ body, choice, request_id: requestId.current }) }, token);
      turn.current += 1;
      setC(r);
      requestId.current = newRequestId();
      if (!choice) setText("");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const button = (m: ChatMessage) => {
    const a = ACTIONS[m.action ?? ""];
    return a && <button className="small secondary" onClick={() => onOpen(a.tab)}>{a.text}</button>;
  };
  return (
    <section className="card">
      <button className="small secondary" onClick={onBack}>Back to conversations</button>
      <h2 style={{ margin: "1rem 0 0" }}>{c.topic_label}</h2>
      <p className="muted" style={{ margin: "0 0 0.75rem" }}>About {c.patient_name}</p>
      <ChatLog messages={c.messages} mine="patient" button={button} />
      <p className="muted" role="status" style={{ margin: "0.75rem 0" }}>{c.waiting
        ? "Waiting for the practice. They answer during working hours, and we'll let you know."
        : c.status === "closed" ? "The practice closed this conversation. Write again if you need anything else." : ""}</p>
      {!c.with_a_person && !c.waiting && <QuickButtons token={token} busy={busy} onPick={(b) => send(b.text, b.choice)} />}
      <Composer id="reply-text" label="Write a message" value={text} onChange={setText} onSend={() => send(text)} busy={busy} error={error} />
    </section>
  );
}
