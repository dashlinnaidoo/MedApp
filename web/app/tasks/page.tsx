"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import PatientPicker from "../PatientPicker";
import StaffNav from "../StaffNav";
import { CLINICAL, FRONT_DESK, api, formatWhen, nice, type Me, type Person, type Role, type Task, type TaskDetail } from "@/lib/api";
import { useLive } from "@/lib/useLive";
import { useStaff } from "@/lib/useStaff";

/*
 * The practice's action centre: everything that needs a person, grouped by the
 * kind of work, most pressing first. Most tasks open and close by themselves
 * with the work (a result is reviewed, a booking is moved).
 */

type Filter = "mine" | "all" | "overdue" | "finished";
const FILTERS: [Filter, string][] = [["mine", "Mine"], ["all", "All"], ["overdue", "Overdue"], ["finished", "Finished"]];
const PATHS: Record<Filter, string> = { mine: "/tasks?mine=true", all: "/tasks", overdue: "/tasks", finished: "/tasks?status=finished" };
const ROLES: Role[] = ["receptionist", "nurse", "doctor", "billing_admin", "practice_manager"];

const TEAM: Record<Role, string> = { receptionist: "reception", nurse: "the nurses", doctor: "the doctors", billing_admin: "billing",
  practice_manager: "the practice manager", system_admin: "the system admin" };

type ToPrint = { id: string; patient_name: string; title: string; body: string; created_at: string };

const closed = (t: Task) => t.status === "done" || t.status === "cancelled";

/** The groups in the order of their most pressing task. */
function byKind(tasks: Task[]): [string, Task[]][] {
  const groups = new Map<string, Task[]>();
  for (const t of tasks) groups.set(t.kind_label, [...(groups.get(t.kind_label) ?? []), t]);
  return [...groups];
}

export default function TasksPage() {
  const me = useStaff();
  const [filter, setFilter] = useState<Filter>("mine");
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [toPrint, setToPrint] = useState<ToPrint[]>([]);
  const [people, setPeople] = useState<Person[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
  const frontDesk = !!me && ["receptionist", "practice_manager", "system_admin"].includes(me.role);

  // A link from a visit opens that task straight away.
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("task");
    if (id) { setOpen(id); setFilter("all"); }
  }, []);

  const load = useCallback(async () => {
    try {
      const rows = await api<Task[]>(PATHS[filter]);
      setTasks(filter === "overdue" ? rows.filter((t) => t.overdue) : rows);
      setError("");
    } catch (e) { setError((e as Error).message); }
    if (frontDesk) api<ToPrint[]>("/messages/to-print").then(setToPrint).catch(() => {});
  }, [filter, frontDesk]);
  useEffect(() => { if (me) load(); }, [me, load]);
  useLive((e) => { if (e.type === "tasks.changed" || e.type === "messages.changed") load(); }, !!me);
  useEffect(() => { if (me) api<Person[]>("/tasks/people").then(setPeople).catch(() => {}); }, [me]);

  if (!me) return (<><StaffNav me={null} /><main><p className="muted">Loading…</p></main></>);
  return (
    <>
      <StaffNav me={me} />
      <main>
        <div className="page-head">
          <div>
            <h1>Tasks</h1>
            <p className="muted">What needs doing in the practice, most pressing first. Many close by themselves when the work is done.</p>
          </div>
          {!adding && <button onClick={() => setAdding(true)}>Add a task</button>}
        </div>
        {error && <p className="alert" role="alert">{error}</p>}
        {adding && <AddTask me={me} people={people} onClose={(added) => { setAdding(false); if (added) load(); }} />}
        <div className="chips" role="group" aria-label="Show" style={{ marginBottom: "1.25rem" }}>
          {FILTERS.map(([k, text]) => (
            <button key={k} aria-pressed={filter === k} onClick={() => { setTasks(null); setFilter(k); }}>{text}</button>
          ))}
        </div>

        {tasks === null && !error && <p className="muted">Loading…</p>}
        {tasks?.length === 0 && (
          <section className="card"><p style={{ margin: 0 }}>{
            filter === "mine" ? "Nothing is waiting for you. Choose All to see the rest of your team's tasks."
              : filter === "overdue" ? "Nothing is overdue." : filter === "finished" ? "No finished tasks yet." : "Nothing is waiting."
          }</p></section>
        )}
        {byKind(tasks ?? []).map(([kind, rows]) => (
          <section key={kind} className="card">
            <h2>{kind} <span className="pill">{rows.length}</span></h2>
            {rows.map((t) => (
              <TaskRow key={t.id} t={t} me={me} people={people} open={open === t.id}
                onToggle={() => setOpen(open === t.id ? null : t.id)} onChanged={load} />
            ))}
          </section>
        ))}

        {frontDesk && filter !== "finished" && toPrint.length > 0 && (
          <section className="card">
            <h2>Messages to print <span className="pill">{toPrint.length}</span></h2>
            <p className="muted">For patients without a phone, or whose message couldn&apos;t be sent. Print it, or phone them.</p>
            {toPrint.map((m) => <PrintRow key={m.id} m={m} onDone={load} />)}
          </section>
        )}
      </main>
    </>
  );
}

function TaskRow({ t, me, people, open, onToggle, onChanged }: {
  t: Task; me: Me; people: Person[]; open: boolean; onToggle: () => void; onChanged: () => void;
}) {
  return (
    <div className={`task p-${closed(t) ? "low" : t.priority}`}>
      <div className="task-head">
        <div>
          <strong>{t.title}</strong>
          <div className="muted">
            {closed(t) ? `${t.status === "done" ? "Done" : "Not needed"}${t.completed_at ? `, ${formatWhen(t.completed_at)}` : ""}${t.outcome ? `: ${t.outcome}` : ""}`
              : <>{t.assigned_to_name ? `With ${t.assigned_to_name}` : `For ${TEAM[t.assigned_role]}`}
                {t.status === "in_progress" && ", started"}{t.due_at && `. Due ${formatWhen(t.due_at)}`}</>}
          </div>
          {!closed(t) && (
            <div className="buttons" style={{ marginTop: 4, gap: "0.4rem" }}>
              {t.priority === "urgent" && <span className="pill s-rejected">Urgent</span>}
              {t.priority === "high" && <span className="pill s-pending">High priority</span>}
              {t.overdue && <span className="pill s-overdue">Overdue</span>}
            </div>
          )}
        </div>
        <div className="buttons">
          {t.link && !closed(t) && <Link href={t.link}><button className="small">Go to it</button></Link>}
          <button className="small secondary" aria-expanded={open} onClick={onToggle}>{open ? "Close" : "Details"}</button>
        </div>
      </div>
      {open && <TaskPanel id={t.id} version={`${t.status}${t.assigned_to_id}`} me={me} people={people} onChanged={onChanged} />}
    </div>
  );
}

const EVENT_WORDS: Record<string, string> = {
  opened: "Added", updated: "Updated", started: "Started", assigned: "Reassigned", note: "Note",
  escalated: "Raised", done: "Done", cancelled: "Not needed",
};

function TaskPanel({ id, version, me, people, onChanged }: {
  id: string; version: string; me: Me; people: Person[]; onChanged: () => void;
}) {
  const [t, setT] = useState<TaskDetail | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(() => api<TaskDetail>(`/tasks/${id}`).then(setT).catch((e) => setError(e.message)), [id]);
  useEffect(() => { load(); }, [load, version]);

  async function act(action: string, body: object = {}) {
    setBusy(true); setError("");
    try {
      await api(`/tasks/${id}/${action}`, { method: "POST", body: JSON.stringify(body) });
      if (action !== "assign" && action !== "start") setNote("");
      await load();
      onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  if (!t) return error ? <p className="alert" role="alert">{error}</p> : <p className="muted">Loading…</p>;
  const canHave = t.clinical ? people.filter((p) => CLINICAL.includes(p.role)) : people;
  return (
    <div className="task-body">
      <div>
        {t.detail && <p style={{ whiteSpace: "pre-wrap", marginTop: 0 }}>{t.detail}</p>}
        {t.patient_id && <p style={{ margin: "0.25rem 0" }}>Patient: {FRONT_DESK.includes(me.role)
          ? <Link href={`/patients/${t.patient_id}`}>{t.patient_name}</Link> : <strong>{t.patient_name}</strong>}</p>}
        {t.completion_criteria && <p className="muted" style={{ margin: "0.25rem 0" }}>Finished when: {t.completion_criteria}</p>}
        {error && <p className="alert" role="alert">{error}</p>}
        {!closed(t) && (<>
          <label htmlFor={`who-${id}`}>Who has it</label>
          <select id={`who-${id}`} value={t.assigned_to_id ?? ""} disabled={busy}
            onChange={(e) => act("assign", { assigned_to_id: e.target.value || null })}>
            <option value="">Anyone: {nice(t.assigned_role)}</option>
            {canHave.map((p) => <option key={p.id} value={p.id}>{p.full_name} ({nice(p.role)})</option>)}
          </select>
          <label htmlFor={`note-${id}`}>Note{t.needs_outcome ? " (needed to finish this one)" : ""}</label>
          <textarea id={`note-${id}`} value={note} maxLength={300} placeholder="What you did, or what still has to happen"
            onChange={(e) => setNote(e.target.value)} />
          <div className="buttons" style={{ marginTop: "0.75rem" }}>
            <button className="small" disabled={busy} onClick={() => act("done", { outcome: note })}>Done</button>
            {!(t.status === "in_progress" && t.assigned_to_id === me.id) && (
              <button className="small secondary" disabled={busy} onClick={() => act("start")}>I&apos;m busy with it</button>
            )}
            <button className="small secondary" disabled={busy || !note.trim()} onClick={() => act("note", { note })}>Save note</button>
            <button className="small secondary" disabled={busy} onClick={() => act("cancel", { outcome: note })}>Not needed</button>
          </div>
        </>)}
      </div>
      <div>
        <h3>History</h3>
        <ul className="history">
          {t.events.map((e, i) => (
            <li key={i}><strong>{EVENT_WORDS[e.action] ?? nice(e.action)}</strong>{e.note && `: ${e.note}`}
              <div className="muted">{e.actor_name}, {formatWhen(e.at)}</div></li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function AddTask({ me, people, onClose }: { me: Me; people: Person[]; onClose: (added: boolean) => void }) {
  const clinician = CLINICAL.includes(me.role);
  // Sent with the form, so a double tap adds one task.
  const [requestId] = useState(() => `${Date.now()}-${Math.random().toString(36).slice(2)}`);
  const [form, setForm] = useState({ title: "", detail: "", who: `role:${me.role === "system_admin" ? "receptionist" : me.role}`, priority: "normal", due: "" });
  const [clinical, setClinical] = useState(false);
  const [patient, setPatient] = useState<{ id: string; name: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const allowed = (r: Role) => !clinical || CLINICAL.includes(r);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    const [type, value] = form.who.split(":");
    try {
      await api("/tasks", { method: "POST", body: JSON.stringify({
        title: form.title, detail: form.detail, priority: form.priority, kind: clinical ? "clinical" : "general",
        assigned_role: type === "role" ? value : null, assigned_to_id: type === "person" ? value : null,
        // The form's time is the practice's own time, whatever the computer is set to.
        due_at: form.due ? `${form.due}:00+02:00` : null, patient_id: patient?.id ?? null, request_id: requestId,
      }) });
      onClose(true);
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  return (
    <form className="card" onSubmit={save}>
      <h2>Add a task</h2>
      {error && <p className="alert" role="alert">{error}</p>}
      <label htmlFor="title">What needs to be done?</label>
      <input id="title" required maxLength={200} value={form.title} onChange={set("title")} autoFocus />
      <label htmlFor="detail">More detail (optional)</label>
      <textarea id="detail" maxLength={2000} value={form.detail} onChange={set("detail")} />
      {clinician && (
        <label style={{ fontWeight: 400 }}><input type="checkbox" style={{ width: "auto", marginRight: 8, minHeight: 0 }} checked={clinical}
          onChange={(e) => { setClinical(e.target.checked); if (e.target.checked) setForm({ ...form, who: `role:${me.role}` }); }} />
          This is about a patient&apos;s health, so only doctors and nurses may see it</label>
      )}
      <div className="row" style={{ alignItems: "flex-start" }}>
        <div><label htmlFor="who">Who should do it?</label>
          <select id="who" value={form.who} onChange={set("who")}>
            <optgroup label="Anyone in the role">
              {ROLES.filter(allowed).map((r) => <option key={r} value={`role:${r}`}>{nice(r)}</option>)}
            </optgroup>
            <optgroup label="One person">
              {people.filter((p) => allowed(p.role)).map((p) => <option key={p.id} value={`person:${p.id}`}>{p.full_name}</option>)}
            </optgroup>
          </select></div>
        <div><label htmlFor="priority">Priority</label>
          <select id="priority" value={form.priority} onChange={set("priority")}>
            {["urgent", "high", "normal", "low"].map((p) => <option key={p} value={p}>{nice(p)}</option>)}
          </select></div>
        <div><label htmlFor="due">Due (optional)</label>
          <input id="due" type="datetime-local" value={form.due} onChange={set("due")} /></div>
      </div>
      {FRONT_DESK.includes(me.role) && (patient
        ? <p>About <strong>{patient.name}</strong> <button type="button" className="small secondary" onClick={() => setPatient(null)}>Change</button></p>
        : <><h3>Which patient is it about? (optional)</h3><PatientPicker onPick={(p) => setPatient({ id: p.id, name: `${p.first_name} ${p.last_name}` })} /></>)}
      <div className="buttons" style={{ marginTop: "1rem" }}>
        <button type="submit" disabled={busy}>Add task</button>
        <button type="button" className="secondary" onClick={() => onClose(false)}>Cancel</button>
      </div>
    </form>
  );
}

/** Opens a plain page with just the message, ready for the printer. */
function print(m: ToPrint) {
  const w = window.open("", "_blank", "width=480,height=600");
  if (!w) return false;
  const d = w.document;
  d.title = m.title;
  d.body.style.cssText = "font: 18px/1.5 sans-serif; margin: 2rem";
  for (const [tag, text] of [["h1", m.title], ["p", m.patient_name], ["p", m.body]] as const) {
    const el = d.createElement(tag);
    el.textContent = text;
    d.body.append(el);
  }
  w.print();
  return true;
}

function PrintRow({ m, onDone }: { m: ToPrint; onDone: () => void }) {
  const [error, setError] = useState("");
  async function done() {
    try { await api(`/messages/${m.id}/printed`, { method: "POST" }); onDone(); }
    catch (e) { setError((e as Error).message); }
  }
  return (
    <div className="task">
      <div className="task-head">
        <div><strong>{m.patient_name}</strong>: {m.title}<div className="muted">{m.body}</div>
          {error && <p className="error" role="alert">{error}</p>}</div>
        <div className="buttons">
          <button className="small" onClick={() => { if (!print(m)) setError("Your browser blocked the print window. Allow pop-ups for this site."); }}>Print</button>
          <button className="small secondary" onClick={done}>Patient has it</button>
        </div>
      </div>
    </div>
  );
}
