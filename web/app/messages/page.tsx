"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { ChatLog, Composer } from "../Chat";
import PatientPicker from "../PatientPicker";
import StaffNav from "../StaffNav";
import { FRONT_DESK, api, formatWhen, nice, type Me, type Patient, type Person, type Role } from "@/lib/api";
import { canSeeTopic, newRequestId, type Conversation, type ConversationDetail, type Topic } from "@/lib/messages";
import { useLive } from "@/lib/useLive";
import { useStaff } from "@/lib/useStaff";

/*
 * The practice's inbox. The automatic reply answers routine questions; what it can't
 * answer waits here. Medical questions only show to doctors and nurses, accounts also to billing.
 */

type Filter = "waiting" | "mine" | "open" | "closed";
const FILTERS: [Filter, string][] = [["waiting", "Waiting"], ["mine", "Mine"], ["open", "All open"], ["closed", "Closed"]];
const PATHS: Record<Filter, string> = { waiting: "status=waiting", mine: "mine=true&status=open", open: "status=open", closed: "status=closed" };
const EMPTY: Record<Filter, string> = { waiting: "No one is waiting for an answer.", mine: "No conversations have been given to you.",
  open: "No open conversations.", closed: "No closed conversations yet." };
type Who = { id: string; name: string };

/** Keeps the address in step, so a refresh or a shared link opens the same conversation. */
const setAddress = (query: string) => window.history.replaceState(null, "", `/messages${query}`);

export default function MessagesPage() {
  const me = useStaff();
  const [filter, setFilter] = useState<Filter>("waiting");
  const [topic, setTopic] = useState("");
  const [only, setOnly] = useState<Who | null>(null);
  const [rows, setRows] = useState<Conversation[] | null>(null);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [people, setPeople] = useState<Person[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [writing, setWriting] = useState(false);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState("");
  // Half-written answers, kept while looking at another conversation.
  const drafts = useRef<Record<string, string>>({});
  const canStart = !!me && FRONT_DESK.includes(me.role);

  const show = useCallback((id: string | null) => {
    setOpen(id); setWriting(false); setAddress(id ? `?id=${id}` : "");
  }, []);

  useEffect(() => {
    if (!me) return;
    const q = new URLSearchParams(window.location.search);
    if (q.get("id")) { setOpen(q.get("id")); setFilter("open"); }
    const patient = q.get("patient");
    if (patient) {
      api<Patient>(`/patients/${patient}`).then((p) => { setOnly({ id: p.id, name: `${p.first_name} ${p.last_name}` }); setWriting(true); })
        .catch((e) => setError(e.message));
    }
    api<Topic[]>("/conversations/topics").then(setTopics).catch(() => {});
    api<Person[]>("/tasks/people").then(setPeople).catch(() => {});
  }, [me]);

  const latest = useRef(0);
  const load = useCallback(async () => {
    const n = ++latest.current;
    const q = `${only ? `status=all&patient_id=${only.id}` : PATHS[filter]}${topic ? `&topic=${topic}` : ""}`;
    try {
      const r = await api<Conversation[]>(`/conversations?${q}`);
      if (n === latest.current) { setRows(r); setError(""); }
    } catch (e) { if (n === latest.current) setError((e as Error).message); }
  }, [filter, topic, only]);
  useEffect(() => { if (me) load(); }, [me, load]);
  useLive((e) => {
    if (e.type === "conversations.changed" || e.type === "tasks.changed") { load(); setVersion((v) => v + 1); }
  }, !!me);

  if (!me) return (<><StaffNav me={null} /><main><p className="muted">Loading…</p></main></>);
  return (
    <>
      <StaffNav me={me} />
      <main>
        <div className="page-head">
          <div>
            <h1>Messages</h1>
            <p className="muted">Questions from patients. Routine ones are answered automatically, the rest wait here.</p>
          </div>
          {canStart && !writing && <button onClick={() => { setWriting(true); setOpen(null); setAddress(""); }}>Write to a patient</button>}
        </div>
        {error && <p className="alert" role="alert">{error}</p>}
        <div className="page-head" style={{ alignItems: "center", marginBottom: "1rem" }}>
          {only ? (
            <div className="buttons"><strong>Conversations with {only.name}</strong>
              <button className="small secondary" onClick={() => { setOnly(null); setRows(null); setWriting(false); setAddress(""); }}>Show everyone</button></div>
          ) : (
            <div className="chips" role="group" aria-label="Show">
              {FILTERS.map(([k, text]) => (
                <button key={k} aria-pressed={filter === k} onClick={() => { setRows(null); setFilter(k); }}>{text}</button>
              ))}
            </div>
          )}
          {topics.length > 1 && (
            <select aria-label="Topic" style={{ width: "auto" }} value={topic} onChange={(e) => { setRows(null); setTopic(e.target.value); }}>
              <option value="">All topics</option>
              {topics.map((t) => <option key={t.topic} value={t.topic}>{t.label}</option>)}
            </select>
          )}
        </div>

        <div className={`inbox${open || writing ? " showing" : ""}`}>
          <section className="card list" aria-label="Conversations">
            {rows === null && !error && <p className="muted">Loading…</p>}
            {rows?.length === 0 && <p>{only ? "No conversations yet." : topic ? "Nothing on this topic." : EMPTY[filter]}</p>}
            {rows?.map((c) => (
              <button key={c.id} className={`chat-row${c.urgent ? " urgent" : ""}`} aria-current={open === c.id ? "true" : undefined}
                onClick={() => show(c.id)}>
                <span className="top"><strong>{c.patient_name}</strong>
                  {c.urgent ? <span className="pill s-urgent">Possible emergency</span>
                    : c.unread > 0 ? <span className="pill s-new">{c.unread} new</span>
                    : c.needs_staff ? <span className="pill s-pending">Waiting</span>
                    : c.status === "closed" ? <span className="pill">Closed</span> : null}</span>
                <span className="preview">{c.preview}</span>
                <span className="muted">{c.topic_label}{c.assigned_to_name && `, with ${c.assigned_to_name}`} · {formatWhen(c.last_message_at)}</span>
              </button>
            ))}
          </section>
          {writing ? (
            <WriteFirst topics={topics} to={only} onCancel={() => { setWriting(false); }} onSent={(c) => { show(c.id); load(); }} />
          ) : open ? (
            <Pane key={open} id={open} me={me} topics={topics} people={people} version={version} drafts={drafts.current}
              onChanged={load} onGone={() => { show(null); load(); }} />
          ) : (
            <section className="card"><p className="muted" style={{ margin: 0 }}>Choose a conversation to read and answer it.</p></section>
          )}
        </div>
      </main>
    </>
  );
}

function Pane({ id, me, topics, people, version, drafts, onChanged, onGone }: {
  id: string; me: Me; topics: Topic[]; people: Person[]; version: number; drafts: Record<string, string>;
  onChanged: () => void; onGone: () => void;
}) {
  const [c, setC] = useState<ConversationDetail | null>(null);
  const [text, setText] = useState(drafts[id] ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [missing, setMissing] = useState("");
  const [passing, setPassing] = useState<Topic | null>(null);
  const [adding, setAdding] = useState(false);
  const requestId = useRef(newRequestId());
  const type = (v: string) => { setText(v); drafts[id] = v; };

  const latest = useRef(0);
  const load = useCallback(async () => {
    const n = ++latest.current;
    try {
      const r = await api<ConversationDetail>(`/conversations/${id}`);
      if (n === latest.current) setC(r);
    } catch (e) { if (n === latest.current) { setC(null); setMissing((e as Error).message); } }
  }, [id]);
  useEffect(() => { load(); }, [load, version]);

  async function act(path: string, body: object) {
    setError(""); setBusy(true);
    try {
      const r = await api<ConversationDetail | undefined>(`/conversations/${id}/${path}`, { method: "POST", body: JSON.stringify(body) });
      latest.current += 1;
      if (r) setC(r);
      onChanged();
      return true;
    } catch (e) { setError((e as Error).message); return false; }
    finally { setBusy(false); }
  }

  async function send() {
    const sent = await act("messages", { body: text, request_id: requestId.current, seen_message_id: c?.messages[c.messages.length - 1]?.id });
    if (sent) { type(""); requestId.current = newRequestId(); } else load();  // shows a colleague's answer
  }

  async function changeTopic(t: Topic) {
    if (!canSeeTopic(me.role, t)) { setPassing(t); return; }
    if (await act("topic", { topic: t.topic })) load();
  }

  if (!c) return (
    <section className="card">
      {missing ? (<>
        <p className="notice">{missing === "Conversation not found"
          ? "This conversation isn't here for you. It may have been passed on to the doctors and nurses." : missing}</p>
        <button className="secondary" onClick={onGone}>Back to the list</button>
      </>) : <p className="muted">Loading…</p>}
    </section>
  );
  const topicsHere = topics.some((t) => t.clinical) || c.clinical ? topics : [...topics, ...PASS_ON];
  const able = people.filter((p) => canSeeTopic(p.role, c));
  return (
    <section className="card" aria-label={`Conversation with ${c.patient_name}`}>
      <button className="small secondary only-narrow" style={{ marginBottom: "0.75rem" }} onClick={onGone}>Back to the list</button>
      <div className="page-head">
        <div>
          <h2 style={{ margin: 0 }}>{FRONT_DESK.includes(me.role) ? <Link href={`/patients/${c.patient_id}`}>{c.patient_name}</Link> : c.patient_name}</h2>
          <p className="muted" style={{ margin: "0 0 0.75rem" }}>
            {c.reader_name !== c.patient_name && `${c.reader_name} reads and writes for them. `}
            {c.phone && <a href={`tel:${c.phone}`}>{c.phone}</a>}</p>
        </div>
        <div className="buttons">
          {!adding && <button className="small secondary" onClick={() => setAdding(true)}>Add a task</button>}
          {c.status === "open" && <button className="small secondary" disabled={busy} onClick={() => act("close", {})}>Close conversation</button>}
        </div>
      </div>
      {c.urgent && <p className="alert" role="alert"><strong>Possible emergency.</strong> Phone {c.reader_name} now{c.phone && <> on <a
        href={`tel:${c.phone}`} style={{ color: "inherit" }}>{c.phone}</a></>}. Don&apos;t only answer here.</p>}
      <div className="chat-tools">
        <div><label htmlFor="c-topic">Topic</label>
          <select id="c-topic" value={c.topic} disabled={busy} onChange={(e) => { const t = topicsHere.find((x) => x.topic === e.target.value); if (t) changeTopic(t); }}>
            {topicsHere.filter((t) => !c.clinical || t.clinical).map((t) => <option key={t.topic} value={t.topic}>{t.label}</option>)}
          </select></div>
        <div><label htmlFor="c-who">Who answers</label>
          <select id="c-who" value={c.assigned_to_id ?? ""} disabled={busy} onChange={(e) => act("assign", { assigned_to_id: e.target.value || null })}>
            <option value="">Anyone on the team</option>
            {able.map((p) => <option key={p.id} value={p.id}>{p.id === me.id ? "Me" : `${p.full_name}, ${nice(p.role).toLowerCase()}`}</option>)}
          </select></div>
      </div>
      {passing && (
        <div className="notice">
          <p style={{ marginTop: 0 }}>Pass this to the people who handle <strong>{passing.label.toLowerCase()}</strong>? You won&apos;t see this conversation any more.</p>
          <p className="buttons" style={{ margin: 0 }}>
            <button className="small" disabled={busy} onClick={async () => { if (await act("topic", { topic: passing.topic })) onGone(); }}>Yes, pass it on</button>
            <button className="small secondary" onClick={() => setPassing(null)}>No, keep it</button>
          </p>
        </div>
      )}
      {adding && <AddTask id={c.id} clinical={c.clinical} me={me} onClose={() => setAdding(false)} />}
      <ChatLog messages={c.messages} mine="staff" />
      {c.status === "closed" && <p className="muted" style={{ margin: "0.75rem 0 0" }}>This conversation is closed. Writing here opens it again.</p>}
      <Composer id="staff-reply" label={`Write to ${c.reader_name}`} value={text} onChange={type} onSend={send} busy={busy} error={error} />
      <p className="muted" style={{ margin: "0.6rem 0 0" }}>They get a notification that there is a message, without what it says.</p>
    </section>
  );
}

/** Reception can pass a medical question on, though they can't see that topic themselves. */
const PASS_ON: Topic[] = [
  { topic: "results_or_medical", label: "Results or medical question", clinical: true },
  { topic: "repeat_prescription", label: "Repeat prescription", clinical: true },
];
const ROLES: Role[] = ["receptionist", "nurse", "doctor", "billing_admin", "practice_manager"];

function AddTask({ id, clinical, me, onClose }: { id: string; clinical: boolean; me: Me; onClose: () => void }) {
  const [requestId] = useState(newRequestId);
  const [title, setTitle] = useState("");
  const [role, setRole] = useState<Role>(me.role === "system_admin" ? "receptionist" : me.role);
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  async function save(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      await api(`/conversations/${id}/task`, { method: "POST", body: JSON.stringify({ title, assigned_role: role,
        // The form's time is the practice's own time, whatever the computer is set to.
        due_at: due ? `${due}:00+02:00` : null, request_id: requestId }) });
      setDone(true);
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }
  if (done) return (<p className="notice row"><span className="ok">Task added.</span>
    <button className="small secondary" style={{ flex: "0 0 auto" }} onClick={onClose}>Close</button></p>);
  return (
    <form className="scan-box" style={{ marginBottom: "1rem" }} onSubmit={save}>
      <label htmlFor="ct-title" style={{ marginTop: 0 }}>What needs to be done?</label>
      <input id="ct-title" value={title} maxLength={200} required onChange={(e) => setTitle(e.target.value)} />
      {clinical && !["doctor", "nurse"].includes(role) && <p className="muted" style={{ margin: "0.3rem 0 0" }}>Leave out anything medical: {nice(role).toLowerCase()} will read this.</p>}
      <div className="row">
        <div><label htmlFor="ct-role">For</label>
          <select id="ct-role" value={role} onChange={(e) => setRole(e.target.value as Role)}>{ROLES.map((r) => <option key={r} value={r}>{nice(r)}</option>)}</select></div>
        <div><label htmlFor="ct-due">By when (optional)</label>
          <input id="ct-due" type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} /></div>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <p className="buttons" style={{ marginBottom: 0 }}><button type="submit" className="small" disabled={busy}>Add task</button>
        <button type="button" className="small secondary" onClick={onClose}>Cancel</button></p>
    </form>
  );
}

function WriteFirst({ topics, to, onCancel, onSent }: {
  topics: Topic[]; to: Who | null; onCancel: () => void; onSent: (c: ConversationDetail) => void;
}) {
  const [patient, setPatient] = useState<Who | null>(to);
  const [topic, setTopic] = useState("booking");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [requestId] = useState(newRequestId);
  async function send() {
    if (!patient) { setError("Choose the patient first."); return; }
    setBusy(true); setError("");
    try {
      onSent(await api<ConversationDetail>("/conversations", { method: "POST",
        body: JSON.stringify({ patient_id: patient.id, topic, body: text, request_id: requestId }) }));
    } catch (e) { setError((e as Error).message); setBusy(false); }
  }
  return (
    <section className="card">
      <div className="page-head"><h2>Write to a patient</h2>
        <button className="small secondary" onClick={onCancel}>Cancel</button></div>
      {patient ? (
        <p><strong>{patient.name}</strong> <button className="small secondary" style={{ marginLeft: "0.5rem" }} onClick={() => setPatient(null)}>Change</button></p>
      ) : <PatientPicker onPick={(p) => setPatient({ id: p.id, name: `${p.first_name} ${p.last_name}` })} />}
      <label htmlFor="w-topic">What is it about?</label>
      <select id="w-topic" value={topic} onChange={(e) => setTopic(e.target.value)}>
        {topics.map((t) => <option key={t.topic} value={t.topic}>{t.label}</option>)}
      </select>
      <Composer id="w-text" label="Your message" value={text} onChange={setText} onSend={send} busy={busy} error={error} />
      <p className="muted" style={{ margin: "0.6rem 0 0" }}>The patient reads it in the app or on the website, after signing in. For a child, the parent gets it.</p>
    </section>
  );
}
