"use client";

import { useCallback, useEffect, useState } from "react";
import Choice from "../Choice";
import { api, rands } from "@/lib/api";
import type { PracticeForm, Question, QuestionType, SchemeRule, VisitType } from "@/lib/beforeVisit";
import { MEDICAL_AID_SCHEMES } from "@/lib/options";

/** What the practice manager decides about bookings and getting ready. */
export default function BookingSetup() {
  return <><VisitTypes /><Forms /><SchemeRules /></>;
}

type Note = { text: string; ok: boolean } | null;
const Said = ({ note }: { note: Note }) => note && (
  <p className={note.ok ? "ok" : "error"} role={note.ok ? "status" : "alert"}>{note.text}</p>);

/** Loads a list and saves changes to it, keeping what happened next to the button. */
function useList<T>(path: string) {
  const [rows, setRows] = useState<T[] | null>(null);
  const [note, setNote] = useState<Note>(null);
  const load = useCallback(() => api<T[]>(path).then(setRows).catch((e) => setNote({ text: e.message, ok: false })), [path]);
  useEffect(() => { load(); }, [load]);
  async function save(method: string, to: string, body: unknown, done: string) {
    setNote(null);
    try {
      await api(to, { method, body: body === undefined ? undefined : JSON.stringify(body) });
      setNote({ text: done, ok: true }); await load(); return true;
    } catch (e) { setNote({ text: (e as Error).message, ok: false }); return false; }
  }
  return { rows, note, save };
}

// --- kinds of visit ------------------------------------------------------------

const NEW_TYPE = { id: "", name: "", minutes: 15, online: true, active: true, tariff_code: null, order: 0 } as VisitType;

function VisitTypes() {
  const { rows, note, save } = useList<VisitType>("/visit-types");
  const [prices, setPrices] = useState<{ code: string; description: string; amount_cents: number }[]>([]);
  const [edit, setEdit] = useState<VisitType | null>(null);
  useEffect(() => { api<typeof prices>("/tariffs").then(setPrices).catch(() => {}); }, []);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const { id, ...body } = edit!;
    if (await save(id ? "PATCH" : "POST", id ? `/visit-types/${id}` : "/visit-types", body, `${body.name} saved.`)) setEdit(null);
  }
  return (
    <section className="card">
      <h2>Kinds of visit</h2>
      <p className="muted">How long each kind takes, whether patients can book it themselves, and what it costs. The cost is shown to the
        patient while they get ready.</p>
      {rows && rows.length > 0 && (
        <div className="table-wrap"><table>
          <thead><tr><th>Name</th><th>Length</th><th>Patients can book</th><th>Price</th><th /></tr></thead>
          <tbody>{rows.map((t) => {
            const price = prices.find((p) => p.code === t.tariff_code);
            return (
              <tr key={t.id}><td>{t.name}{!t.active && <span className="muted"> (not in use)</span>}</td><td>{t.minutes} min</td>
                <td>{t.online ? "Yes" : "No, only reception"}</td>
                <td>{t.tariff_code ? `${t.tariff_code}${price ? `, ${rands(price.amount_cents)}` : ""}` : <span className="muted">None</span>}</td>
                <td><div className="buttons" style={{ justifyContent: "flex-end" }}>
                  <button className="small secondary" aria-label={`Change ${t.name}`} onClick={() => setEdit(t)}>Change</button>
                  <button className="small secondary" aria-label={`Remove ${t.name}`} onClick={() => save("DELETE", `/visit-types/${t.id}`, undefined, `${t.name} removed.`)}>Remove</button></div></td></tr>
            );
          })}</tbody>
        </table></div>
      )}
      {rows?.length === 0 && <p className="muted">None set up. Until then a standard list is used and the doctor&apos;s calendar decides the length.</p>}
      <Said note={note} />
      {!edit ? <p style={{ marginBottom: 0 }}><button onClick={() => setEdit({ ...NEW_TYPE, order: (rows?.at(-1)?.order ?? 0) + 1 })}>Add a kind of visit</button></p> : (
        <form className="scan-box" onSubmit={submit}>
          <div className="row">
            <div><label htmlFor="vt-name">Name</label>
              <input id="vt-name" required maxLength={100} value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></div>
            <div><label htmlFor="vt-min">Length in minutes</label>
              <input id="vt-min" type="number" required min={5} max={240} step={5} value={edit.minutes || ""} onChange={(e) => setEdit({ ...edit, minutes: Number(e.target.value) })} /></div>
            <div><label htmlFor="vt-price">Price</label>
              <select id="vt-price" value={edit.tariff_code ?? ""} onChange={(e) => setEdit({ ...edit, tariff_code: e.target.value || null })}>
                <option value="">Don&apos;t show a price</option>
                {prices.map((p) => <option key={p.code} value={p.code}>{p.code} {p.description}, {rands(p.amount_cents)}</option>)}
              </select></div>
          </div>
          <Tick checked={edit.online} onChange={(online) => setEdit({ ...edit, online })}>Patients can book it themselves</Tick>
          <Tick checked={edit.active} onChange={(active) => setEdit({ ...edit, active })}>In use</Tick>
          <p className="buttons" style={{ marginBottom: 0 }}><button type="submit">Save</button>
            <button type="button" className="secondary" onClick={() => setEdit(null)}>Cancel</button></p>
        </form>
      )}
    </section>
  );
}

function Tick({ checked, onChange, children }: { checked: boolean; onChange: (v: boolean) => void; children: React.ReactNode }) {
  return <label style={{ fontWeight: 400 }}><input type="checkbox" style={{ width: "auto", minHeight: 0, marginRight: 8 }} checked={checked}
    onChange={(e) => onChange(e.target.checked)} />{children}</label>;
}

// --- forms -----------------------------------------------------------------------

const TYPES: Record<QuestionType, string> = { text: "Short answer", long_text: "Long answer", yes_no: "Yes or no", choice: "Choose one", date: "Date" };
const NEW_QUESTION: Question = { id: "", label: "", type: "text", required: false, options: [] };
const NEW_FORM: PracticeForm = { id: "", title: "", intro: "", questions: [NEW_QUESTION], applies_to: "all", active: true, version: 1 };

function Forms() {
  const { rows, note, save } = useList<PracticeForm>("/practice-forms");
  const [edit, setEdit] = useState<PracticeForm | null>(null);
  return (
    <section className="card">
      <h2>Forms before a visit</h2>
      <p className="muted">Patients fill these in on their phone and sign with their name. Only doctors and nurses can read the answers.</p>
      {rows?.length === 0 && <p className="muted">No forms yet.</p>}
      {rows && rows.length > 0 && (
        <div className="table-wrap"><table>
          <thead><tr><th>Form</th><th>Questions</th><th>For</th><th /></tr></thead>
          <tbody>{rows.map((f) => (
            <tr key={f.id}><td>{f.title}{!f.active && <span className="muted"> (not in use)</span>}</td><td>{f.questions.length}</td>
              <td>{f.applies_to === "new" ? "New patients" : "Everyone, once a year"}</td>
              <td style={{ textAlign: "right" }}><button className="small secondary" aria-label={`Change ${f.title}`} onClick={() => setEdit(f)}>Change</button></td></tr>
          ))}</tbody>
        </table></div>
      )}
      <Said note={note} />
      {edit ? (
        <FormEditor key={edit.id} form={edit} onCancel={() => setEdit(null)} onSave={async (f) => {
          const { id, version: _kept, ...body } = f;
          if (await save(id ? "PATCH" : "POST", id ? `/practice-forms/${id}` : "/practice-forms", body, `${f.title} saved.`)) setEdit(null);
        }} />
      ) : <p style={{ marginBottom: 0 }}><button onClick={() => setEdit(NEW_FORM)}>Add a form</button></p>}
    </section>
  );
}

function FormEditor({ form, onSave, onCancel }: { form: PracticeForm; onSave: (f: PracticeForm) => void; onCancel: () => void }) {
  const [f, setF] = useState(form);
  const change = (i: number, part: Partial<Question>) => setF({ ...f, questions: f.questions.map((q, j) => (j === i ? { ...q, ...part } : q)) });
  const swap = (i: number, j: number) => { const q = [...f.questions]; [q[i], q[j]] = [q[j], q[i]]; setF({ ...f, questions: q }); };
  return (
    <form className="scan-box" onSubmit={(e) => { e.preventDefault(); onSave(f); }}>
      <div className="row">
        <div><label htmlFor="pf-title">Name of the form</label>
          <input id="pf-title" required maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></div>
        <div><label htmlFor="pf-for">Who fills it in</label>
          <select id="pf-for" value={f.applies_to} onChange={(e) => setF({ ...f, applies_to: e.target.value as "new" | "all" })}>
            <option value="all">Everyone, once a year</option><option value="new">New patients only</option></select></div>
      </div>
      <label htmlFor="pf-intro">What to read first <span className="muted" style={{ fontWeight: 400 }}>(optional)</span></label>
      <textarea id="pf-intro" value={f.intro} onChange={(e) => setF({ ...f, intro: e.target.value })} />
      <h3>Questions</h3>
      {f.questions.map((q, i) => (
        <div key={i} className="rx" style={{ background: "var(--surface)" }}>
          <div className="row">
            <div style={{ flex: "3 1 260px" }}><label htmlFor={`q-${i}`} style={{ marginTop: 0 }}>Question {i + 1}</label>
              <input id={`q-${i}`} required maxLength={300} value={q.label} onChange={(e) => change(i, { label: e.target.value })} /></div>
            <div><label htmlFor={`t-${i}`} style={{ marginTop: 0 }}>Answer</label>
              <select id={`t-${i}`} value={q.type} onChange={(e) => change(i, { type: e.target.value as QuestionType })}>
                {Object.entries(TYPES).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></div>
          </div>
          {q.type === "choice" && (<>
            <label htmlFor={`o-${i}`}>Choices, one on each line</label>
            <textarea id={`o-${i}`} required value={q.options.join("\n")} onChange={(e) => change(i, { options: e.target.value.split("\n") })} /></>)}
          <Tick checked={q.required} onChange={(required) => change(i, { required })}>Must be answered</Tick>
          <div className="buttons">
            {i > 0 && <button type="button" className="small secondary" onClick={() => swap(i, i - 1)}>Move up</button>}
            {i < f.questions.length - 1 && <button type="button" className="small secondary" onClick={() => swap(i, i + 1)}>Move down</button>}
            {f.questions.length > 1 && <button type="button" className="small secondary" onClick={() => setF({ ...f, questions: f.questions.filter((_, j) => j !== i) })}>Remove</button>}
          </div>
        </div>
      ))}
      <p style={{ marginTop: 0 }}><button type="button" className="small secondary" onClick={() => setF({ ...f, questions: [...f.questions, NEW_QUESTION] })}>Add a question</button></p>
      <Tick checked={f.active} onChange={(active) => setF({ ...f, active })}>In use</Tick>
      {form.id && <p className="muted">If you change the wording, patients are asked to fill it in again. Earlier answers keep the questions they were given for.</p>}
      <p className="buttons" style={{ marginBottom: 0 }}><button type="submit">Save form</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button></p>
    </form>
  );
}

// --- what each scheme asks for ------------------------------------------------------

const PAPERS: [string, string][] = [["medical_aid_card", "Medical aid card"], ["prescription", "Prescription"], ["sick_note", "Sick note"]];
const NEW_RULE: SchemeRule = { id: "", scheme: "", required_documents: ["medical_aid_card"], how_to_claim: "", authorisation_note: "" };

function SchemeRules() {
  const { rows, note, save } = useList<SchemeRule>("/scheme-rules");
  const [edit, setEdit] = useState<SchemeRule | null>(null);
  const known = PAPERS.map(([k]) => k);
  const paper = (d: string) => PAPERS.find(([k]) => k === d)?.[1] ?? d;
  return (
    <section className="card">
      <h2>What each medical aid asks for</h2>
      <p className="muted">Reception is told when one of these documents is missing before a visit.</p>
      {rows?.length === 0 && <p className="muted">None set up yet.</p>}
      {rows?.map((r) => (
        <div key={r.id} className="rx">
          <div className="task-head"><div><strong>{r.scheme}</strong>
            <div className="muted">{r.required_documents.length ? `Needs: ${r.required_documents.map(paper).join(", ")}` : "No documents needed"}</div>
            {r.authorisation_note && <div>Authorisation: {r.authorisation_note}</div>}
            {r.how_to_claim && <div style={{ whiteSpace: "pre-wrap" }}>How to claim: {r.how_to_claim}</div>}</div>
          <div className="buttons"><button className="small secondary" aria-label={`Change ${r.scheme}`} onClick={() => setEdit(r)}>Change</button>
            <button className="small secondary" aria-label={`Remove ${r.scheme}`} onClick={() => save("DELETE", `/scheme-rules/${r.id}`, undefined, `${r.scheme} removed.`)}>Remove</button></div></div>
        </div>
      ))}
      <Said note={note} />
      {!edit ? <p style={{ marginBottom: 0 }}><button onClick={() => setEdit(NEW_RULE)}>Add a medical aid</button></p> : (
        <form className="scan-box" onSubmit={async (e) => {
          e.preventDefault();
          const { id: _same, ...body } = edit;
          if (await save("PUT", "/scheme-rules", body, `${edit.scheme} saved.`)) setEdit(null);
        }}>
          {edit.id ? <h3 style={{ marginTop: 0 }}>{edit.scheme}</h3> : (<>
            <label htmlFor="sr-scheme">Medical aid</label>
            <Choice id="sr-scheme" ariaLabel="Medical aid" required value={edit.scheme} onChange={(scheme) => setEdit({ ...edit, scheme })} options={MEDICAL_AID_SCHEMES} /></>)}
          <h3>Documents needed before a visit</h3>
          {PAPERS.map(([k, t]) => (
            <Tick key={k} checked={edit.required_documents.includes(k)} onChange={(on) => setEdit({ ...edit,
              required_documents: on ? [k, ...edit.required_documents] : edit.required_documents.filter((d) => d !== k) })}>{t}</Tick>
          ))}
          <label htmlFor="sr-other">Other documents, one on each line <span className="muted" style={{ fontWeight: 400 }}>(matched to the name of the scan)</span></label>
          <textarea id="sr-other" value={edit.required_documents.filter((d) => !known.includes(d)).join("\n")} onChange={(e) => setEdit({ ...edit,
            required_documents: [...edit.required_documents.filter((d) => known.includes(d)), ...(e.target.value ? e.target.value.split("\n") : [])] })} />
          <label htmlFor="sr-auth">When authorisation is needed</label>
          <textarea id="sr-auth" value={edit.authorisation_note} onChange={(e) => setEdit({ ...edit, authorisation_note: e.target.value })} />
          <label htmlFor="sr-how">How to send a claim</label>
          <textarea id="sr-how" value={edit.how_to_claim} onChange={(e) => setEdit({ ...edit, how_to_claim: e.target.value })} />
          <p className="buttons" style={{ marginBottom: 0 }}><button type="submit">Save</button>
            <button type="button" className="secondary" onClick={() => setEdit(null)}>Cancel</button></p>
        </form>
      )}
    </section>
  );
}
