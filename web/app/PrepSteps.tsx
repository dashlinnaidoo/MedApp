"use client";

import { useCallback, useEffect, useState } from "react";
import Choice from "./Choice";
import { CardScan } from "./Documents";
import { ApiError, api, formatWhen, rands } from "@/lib/api";
import type { Prep, PrepField, Question } from "@/lib/beforeVisit";
import { DEPENDANT_CODES, MEDICAL_AID_PLANS, MEDICAL_AID_SCHEMES, RELATIONSHIPS } from "@/lib/options";

/**
 * Getting ready for a visit: details, forms, privacy consent and cost.
 * Used on the patient website, from the link in a message, and by reception
 * with someone who has no phone (`staff`). `base` is where the steps are.
 */
export default function PrepSteps({ base, token, staff = false, onExpired, onChanged }: {
  base: string; token?: string; staff?: boolean; onExpired?: () => void; onChanged?: () => void;
}) {
  const [prep, setPrep] = useState<Prep | null>(null);
  const [error, setError] = useState("");

  const failed = useCallback((e: unknown) => {
    if (e instanceof ApiError && e.status === 401 && onExpired) onExpired();
    else setError((e as Error).message);
  }, [onExpired]);
  useEffect(() => { api<Prep>(base, {}, token).then(setPrep).catch(failed); }, [base, token, failed]);

  /** Saves one step. The answer is all the steps as they are now. */
  async function save(step: string, body?: unknown): Promise<string> {
    try {
      setPrep(await api<Prep>(`${base}/${step}`, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }, token));
      onChanged?.();
      return "";
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) failed(e);
      // The price changed while it was on the screen: show the new one.
      if (e instanceof ApiError && e.status === 409) api<Prep>(base, {}, token).then(setPrep).catch(() => {});
      return (e as Error).message;
    }
  }

  if (!prep) return error ? <p className="alert" role="alert">{error}</p> : <p className="muted">Loading…</p>;
  const child = prep.for_child;
  let n = 0;
  return (
    <>
      {!staff && (
        <section className="card">
          <h2>{prep.patient_name}</h2>
          <p style={{ margin: 0 }}><strong>{formatWhen(prep.starts_at)}</strong>{prep.doctor_name && ` with ${prep.doctor_name}`} · {prep.visit_type}</p>
        </section>
      )}
      {prep.all_done && (
        <p className="notice" role="status"><strong>{staff ? "These steps are all done." : "You're all set."}</strong>
          {!staff && ` There is nothing more to do before the visit. Your check-in code is ${prep.reference}.`}</p>
      )}
      <Details n={++n} prep={prep} base={base} token={token} staff={staff} save={save} />
      {prep.forms.map((f) => (
        <FormStep key={f.id} n={++n} form={f} child={child} staff={staff} save={save} />
      ))}
      <Consent n={++n} prep={prep} staff={staff} save={save} />
      {prep.cost && <Cost key={prep.cost.fee_cents} n={++n} prep={prep} staff={staff} save={save} />}
      {!staff && prep.practice_phone && (
        <p className="muted">Need help? Phone {prep.practice_name} on <a href={`tel:${prep.practice_phone.replace(/\s/g, "")}`}>{prep.practice_phone}</a>.</p>
      )}
    </>
  );
}

type Save = (step: string, body?: unknown) => Promise<string>;

/** A numbered step. Once done it folds away, and can be opened again if `again` is set. */
function Step({ n, title, done, again, children }: {
  n: number; title: string; done: boolean; again?: string; children: (close: () => void) => React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const show = !done || open;
  return (
    <section className="card">
      <div className="step-head">
        <h2 style={{ margin: 0 }}>{n}. {title}</h2>
        <span className={`pill ${done ? "s-completed" : "s-pending"}`}>{done ? "Done" : "To do"}</span>
      </div>
      {show && children(() => setOpen(false))}
      {done && again && !open && <p style={{ margin: "0.5rem 0 0" }}><button type="button" className="small secondary" onClick={() => setOpen(true)}>{again}</button></p>}
    </section>
  );
}

function Details({ n, prep, base, token, staff, save }: { n: number; prep: Prep; base: string; token?: string; staff: boolean; save: Save }) {
  const [form, setForm] = useState<Record<string, string>>(
    () => Object.fromEntries(Object.entries(prep.details).map(([k, v]) => [k, v ?? ""])));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const put = (k: PrepField) => (v: string) => setForm((f) => ({ ...f, [k]: v }));
  const text = (k: PrepField, label: string, type = "text") => (
    <div><label htmlFor={`prep-${k}`}>{label}</label>
      <input id={`prep-${k}`} type={type} value={form[k]} onChange={(e) => put(k)(e.target.value)} /></div>
  );
  const noAid = !form.medical_aid_scheme;
  return (
    <Step n={n} title="Check the details" done={!!prep.details_confirmed_at} again="Look at the details again">
      {(close) => (
        <form onSubmit={async (e) => {
          e.preventDefault(); setBusy(true); setError("");
          const { mobile_number: _shown, ...rest } = form;
          if (!prep.can_change_contact_person) for (const k of ["proxy_name", "proxy_mobile", "proxy_relationship"]) delete rest[k];
          const wrong = await save("details", Object.fromEntries(Object.entries(rest).map(([k, v]) => [k, v.trim() || null])));
          setBusy(false); setError(wrong);
          if (!wrong) close();
        }}>
          <p className="muted">Correct anything that is wrong or has changed, then confirm.</p>
          <p>Cellphone: <strong>{form.mobile_number || "none on file"}</strong>. <span className="muted">{staff ? "Change it on the patient's page: they sign in with it." : "To change it, please ask reception."}</span></p>
          <div className="row">{text("email", "Email", "email")}{text("address", "Home address")}</div>
          <h3>Medical aid</h3>
          <CardScan path={`${base}/medical-aid-card`} token={token} onRead={(d) => setForm((f) => ({
            ...f,
            medical_aid_scheme: d.medical_aid_scheme ?? f.medical_aid_scheme,
            medical_aid_plan: d.medical_aid_plan ?? f.medical_aid_plan,
            medical_aid_number: d.medical_aid_number ?? f.medical_aid_number,
            dependant_code: d.dependant_code ?? f.dependant_code,
          }))} />
          <div className="row" style={{ alignItems: "flex-start" }}>
            <div><label htmlFor="prep-scheme">Medical aid</label>
              <Choice id="prep-scheme" ariaLabel="Medical aid" value={form.medical_aid_scheme} onChange={put("medical_aid_scheme")}
                options={MEDICAL_AID_SCHEMES} placeholder="None (private patient)" /></div>
            {!noAid && <div><label htmlFor="prep-plan">Plan</label>
              <input id="prep-plan" list="prep-plans" value={form.medical_aid_plan} onChange={(e) => put("medical_aid_plan")(e.target.value)} />
              <datalist id="prep-plans">{(MEDICAL_AID_PLANS[form.medical_aid_scheme] ?? []).map((x) => <option key={x} value={x} />)}</datalist></div>}
          </div>
          {!noAid && (
            <div className="row">
              {text("medical_aid_number", "Membership number")}
              <div><label htmlFor="prep-dep">Dependant code (on the card)</label>
                <select id="prep-dep" value={form.dependant_code} onChange={(e) => put("dependant_code")(e.target.value)}>
                  <option value="">Not sure</option>
                  {DEPENDANT_CODES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                </select></div>
            </div>
          )}
          <h3>Who can we phone in an emergency?</h3>
          {prep.can_change_contact_person ? (
            <div className="row" style={{ alignItems: "flex-start" }}>
              {text("proxy_name", "Name")}
              {text("proxy_mobile", "Cellphone", "tel")}
              <div><label htmlFor="prep-rel">Relationship</label>
                <Choice id="prep-rel" ariaLabel="Relationship" value={form.proxy_relationship} onChange={put("proxy_relationship")} options={RELATIONSHIPS} /></div>
            </div>
          ) : (
            <p>{[form.proxy_name, form.proxy_relationship, form.proxy_mobile].filter(Boolean).join(", ")}. <span className="muted">This
              person also gets the messages, so {staff ? "change it on the patient's page" : "please ask reception to change it"}.</span></p>
          )}
          {error && <p className="error" role="alert">{error}</p>}
          <p style={{ marginBottom: 0 }}><button type="submit" disabled={busy}>{busy ? "Saving…" : "The details are correct"}</button></p>
        </form>
      )}
    </Step>
  );
}

function FormStep({ n, form, child, staff, save }: { n: number; form: Prep["forms"][number]; child: boolean; staff: boolean; save: Save }) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function send(step: string, body?: unknown) {
    setBusy(true); setError("");
    setError(await save(step, body));
    setBusy(false);
  }
  return (
    <Step n={n} title={form.title} done={form.done}>
      {() => staff ? (
        <>
          <p className="muted">Give the patient the form on paper. Health answers are for the doctor and nurse, so hand it to them. The
            patient can also fill it in from a link on their own phone.</p>
          {error && <p className="error" role="alert">{error}</p>}
          <button type="button" disabled={busy} onClick={() => send(`forms/${form.id}/paper`)}>Filled in on paper</button>
        </>
      ) : (
        <SignedForm child={child} busy={busy} error={error} button="Send my answers"
          onSign={(signed_name) => send(`forms/${form.id}`, { answers, signed_name })}>
          {form.intro && <p style={{ whiteSpace: "pre-wrap" }}>{form.intro}</p>}
          {form.questions.map((q) => (
            <Answer key={q.id} q={q} name={`${form.id}-${q.id}`} value={answers[q.id] ?? ""}
              onChange={(v) => setAnswers((a) => ({ ...a, [q.id]: v }))} />
          ))}
        </SignedForm>
      )}
    </Step>
  );
}

/** The right control for one question of a form. */
function Answer({ q, name, value, onChange }: { q: Question; name: string; value: string; onChange: (v: string) => void }) {
  const label = <>{q.label}{!q.required && <span className="muted" style={{ fontWeight: 400 }}> (optional)</span>}</>;
  if (q.type === "yes_no" || q.type === "choice") {
    const options = q.type === "yes_no" ? [["yes", "Yes"], ["no", "No"]] : q.options.map((o) => [o, o]);
    return (
      <fieldset className="answers">
        <legend>{label}</legend>
        {options.map(([v, t]) => (
          <label key={v}><input type="radio" name={name} value={v} checked={value === v} required={q.required} onChange={() => onChange(v)} /> {t}</label>
        ))}
        {!q.required && value && <button type="button" className="small secondary" onClick={() => onChange("")}>Clear</button>}
      </fieldset>
    );
  }
  return (
    <div>
      <label htmlFor={name}>{label}</label>
      {q.type === "long_text"
        ? <textarea id={name} required={q.required} value={value} onChange={(e) => onChange(e.target.value)} />
        : <input id={name} type={q.type === "date" ? "date" : "text"} required={q.required} value={value} onChange={(e) => onChange(e.target.value)} />}
    </div>
  );
}

/** Signing is typing your full name. */
function SignedForm({ child, staff, busy, error, button, onSign, children }: {
  child: boolean; staff?: boolean; busy: boolean; error: string; button: string; onSign: (name: string) => void; children: React.ReactNode;
}) {
  const [name, setName] = useState("");
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSign(name); }}>
      {children}
      <label>{staff ? "Name of the person agreeing" : "Your full name, as your signature"}
        {child && <span className="muted" style={{ fontWeight: 400 }}> (the parent or guardian)</span>}
        <input style={{ marginTop: "0.3rem", fontWeight: 400 }} autoComplete={staff ? "off" : "name"} required minLength={2} value={name} onChange={(e) => setName(e.target.value)} /></label>
      {error && <p className="error" role="alert">{error}</p>}
      <p style={{ marginBottom: 0 }}><button type="submit" disabled={busy}>{busy ? "Saving…" : button}</button></p>
    </form>
  );
}

function Consent({ n, prep, staff, save }: { n: number; prep: Prep; staff: boolean; save: Save }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const whose = prep.for_child ? "your child's" : "your";
  return (
    <Step n={n} title="Privacy consent" done={!!prep.consent_at}>
      {() => (
        <SignedForm child={prep.for_child} staff={staff} busy={busy} error={error} button={staff ? "They agree" : "I agree"}
          onSign={async (signed_name) => { setBusy(true); setError(await save("consent", { signed_name })); setBusy(false); }}>
          <p>{staff ? "Read this to the patient, or the parent of a child:" : null} {prep.practice_name} keeps {whose} personal and health
            information to look after {prep.for_child ? "them" : "you"}, and shares what is needed with {whose} medical aid,
            laboratories and other doctors who treat {prep.for_child ? "them" : "you"}. You can ask to see it or correct it at any
            time (Protection of Personal Information Act).</p>
        </SignedForm>
      )}
    </Step>
  );
}

function Cost({ n, prep, staff, save }: { n: number; prep: Prep; staff: boolean; save: Save }) {
  const cost = prep.cost!;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Step n={n} title="What the visit costs" done={!!prep.cost_accepted_at} again="Show the cost">
      {() => (
        <>
          <ul className="history costs">
            <li><span>{cost.description}</span><strong>{rands(cost.fee_cents)}</strong></li>
            {cost.basis === "checked" && <li><span>{staff ? "Medical aid should pay" : "Your medical aid should pay"}</span><span>{rands(cost.aid_cents)}</span></li>}
            {cost.patient_cents !== null && <li><span>{staff ? "Patient pays" : "You pay"}</span><strong>{rands(cost.patient_cents)}</strong></li>}
          </ul>
          <p className="muted">{{
            checked: "This is an estimate. Your medical aid decides what it pays when the claim reaches it.",
            not_checked: "We haven't checked your benefits with your medical aid yet. You pay whatever it doesn't cover.",
            private: "You pay at the practice by card, cash or EFT.",
            inactive: "Your medical aid says this membership isn't active, so you would pay for the visit yourself. Please phone us if that is wrong.",
          }[cost.basis]} The doctor may add other items during the visit, such as an injection. Those cost extra.</p>
          {error && <p className="error" role="alert">{error}</p>}
          {!prep.cost_accepted_at && (
            <button type="button" disabled={busy} onClick={async () => { setBusy(true); setError(await save("cost", { fee_cents: cost.fee_cents })); setBusy(false); }}>
              {staff ? "The patient agrees to this cost" : "I agree to this cost"}</button>
          )}
        </>
      )}
    </Step>
  );
}
