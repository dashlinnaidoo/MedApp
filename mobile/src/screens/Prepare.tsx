import { useEffect, useState, type ReactNode } from "react";
import { ActivityIndicator, ScrollView, Text, View } from "react-native";
import { api, shortWhen } from "../api";
import { rands, type Prep, type PrepField, type Question } from "../beforeVisit";
import { CardScanButton } from "../documents";
import { DEPENDANT_CODES, MEDICAL_AID_SCHEMES } from "../options";
import { Button, Field, Header, Pick, c, s } from "../ui";

const RELATIONSHIPS = ["Spouse or partner", "Parent", "Child", "Sibling", "Grandparent", "Guardian", "Caregiver", "Friend"];
type Save = (step: string, body: unknown) => Promise<string>;

/** Getting ready for a visit: details, forms, privacy consent and cost. The website has the same steps (web/app/PrepSteps.tsx). */
export default function Prepare({ appointmentId, token, onDone }: { appointmentId: string; token: string; onDone: () => void }) {
  const base = `/portal/appointments/${appointmentId}/prep`;
  const [prep, setPrep] = useState<Prep | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api<Prep>(base, {}, token).then(setPrep).catch((e) => setError(e.message)); }, [base, token]);

  const save: Save = async (step, body) => {
    try { setPrep(await api<Prep>(`${base}/${step}`, { method: "POST", body: JSON.stringify(body) }, token)); return ""; }
    catch (e) {
      // The price changed while it was on the screen: show the new one.
      if ((e as { status?: number }).status === 409) api<Prep>(base, {}, token).then(setPrep).catch(() => {});
      return (e as Error).message;
    }
  };

  let n = 0;
  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Header title="Get ready for your visit" subtitle={prep ? `${prep.patient_name}, ${shortWhen(prep.starts_at)}${prep.doctor_name ? ` with ${prep.doctor_name}` : ""}` : undefined} />
      {!prep && !error && <ActivityIndicator color={c.primary} />}
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      {prep && (
        <>
          {prep.all_done && <Text style={s.notice} accessibilityLiveRegion="polite">You&apos;re all set. There is nothing more to do before the visit. Your check-in code is {prep.reference}.</Text>}
          <Details n={++n} prep={prep} base={base} token={token} save={save} />
          {prep.forms.map((f) => <FormStep key={f.id} n={++n} form={f} child={prep.for_child} save={save} />)}
          <Step n={++n} title="Privacy consent" done={!!prep.consent_at}>
            <Text style={s.body}>{consentText(prep)}</Text>
            <Sign child={prep.for_child} button="I agree" onSign={(signed_name) => save("consent", { signed_name })} />
          </Step>
          {prep.cost && <Cost key={prep.cost.fee_cents} n={++n} prep={prep} cost={prep.cost} save={save} />}
        </>
      )}
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}

function consentText(p: Prep) {
  const [whose, them] = p.for_child ? ["your child's", "them"] : ["your", "you"];
  return `${p.practice_name} keeps ${whose} personal and health information to look after ${them}, and shares what is needed with ${whose} medical aid, laboratories and other doctors who treat ${them}. You can ask to see it or correct it at any time (Protection of Personal Information Act).`;
}

/** A numbered step. Once done it folds away, and can be opened again if `again` is set. */
function Step({ n, title, done, again, open = false, onOpen, children }: {
  n: number; title: string; done: boolean; again?: string; open?: boolean; onOpen?: () => void; children: ReactNode;
}) {
  return (
    <View style={[s.section, { gap: 12 }]}>
      <View style={[s.row, { justifyContent: "space-between", alignItems: "flex-start" }]}>
        <Text style={[s.h3, { flex: 1 }]} accessibilityRole="header">{n}. {title}</Text>
        <View style={[s.pill, { backgroundColor: done ? c.doneTint : c.waitingTint }]}>
          <Text style={[s.pillText, { color: done ? c.done : c.waiting }]}>{done ? "Done" : "To do"}</Text>
        </View>
      </View>
      {(!done || open) && children}
      {done && !open && !!again && <Button title={again} variant="secondary" onPress={() => onOpen?.()} />}
    </View>
  );
}

function Details({ n, prep, base, token, save }: { n: number; prep: Prep; base: string; token: string; save: Save }) {
  const [form, setForm] = useState<Record<string, string>>(
    () => Object.fromEntries(Object.entries(prep.details).map(([k, v]) => [k, v ?? ""])));
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const put = (k: PrepField) => (v: string) => setForm((f) => ({ ...f, [k]: v }));

  async function confirm() {
    setBusy(true); setError("");
    const skip = ["mobile_number", ...(prep.can_change_contact_person ? [] : ["proxy_name", "proxy_mobile", "proxy_relationship"])];
    const wrong = await save("details", Object.fromEntries(Object.entries(form).filter(([k]) => !skip.includes(k)).map(([k, v]) => [k, v.trim() || null])));
    setBusy(false); setError(wrong);
    if (!wrong) setOpen(false);
  }
  return (
    <Step n={n} title="Check the details" done={!!prep.details_confirmed_at} again="Look at the details again" open={open} onOpen={() => setOpen(true)}>
      <Text style={s.muted}>Correct anything that is wrong or has changed, then confirm.</Text>
      <Text style={s.body}>Cellphone: {form.mobile_number || "none on file"}. To change it, please ask reception.</Text>
      <Field label="Email" keyboardType="email-address" autoCapitalize="none" value={form.email} onChangeText={put("email")} />
      <Field label="Home address" value={form.address} onChangeText={put("address")} multiline />
      <CardScanButton path={`${base}/medical-aid-card`} token={token} onRead={(d) => setForm((f) => ({
        ...f,
        medical_aid_scheme: d.medical_aid_scheme ?? f.medical_aid_scheme,
        medical_aid_plan: d.medical_aid_plan ?? f.medical_aid_plan,
        medical_aid_number: d.medical_aid_number ?? f.medical_aid_number,
        dependant_code: d.dependant_code ?? f.dependant_code,
      }))} />
      <Pick label="Medical aid" options={[{ value: "", label: "None, private patient" }, ...MEDICAL_AID_SCHEMES]} value={form.medical_aid_scheme} onChange={put("medical_aid_scheme")} other />
      {!!form.medical_aid_scheme && (
        <>
          <Field label="Plan" value={form.medical_aid_plan} onChangeText={put("medical_aid_plan")} placeholder="As printed on the card" />
          <Field label="Membership number" value={form.medical_aid_number} onChangeText={put("medical_aid_number")} />
          <Pick label="Dependant code (on the card)" options={DEPENDANT_CODES} value={form.dependant_code} onChange={put("dependant_code")} />
        </>
      )}
      <Text style={s.label}>Who can we phone in an emergency?</Text>
      {prep.can_change_contact_person ? (
        <>
          <Field label="Their name" value={form.proxy_name} onChangeText={put("proxy_name")} />
          <Field label="Their cellphone" keyboardType="phone-pad" value={form.proxy_mobile} onChangeText={put("proxy_mobile")} />
          <Pick label="Relationship" options={RELATIONSHIPS} value={form.proxy_relationship} onChange={put("proxy_relationship")} other />
        </>
      ) : (
        <Text style={s.body}>{[form.proxy_name, form.proxy_relationship, form.proxy_mobile].filter(Boolean).join(", ")}. This person also gets the messages, so please ask reception to change it.</Text>
      )}
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      <Button title={busy ? "Saving…" : "The details are correct"} disabled={busy} onPress={confirm} />
    </Step>
  );
}

function FormStep({ n, form, child, save }: { n: number; form: Prep["forms"][number]; child: boolean; save: Save }) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  return (
    <Step n={n} title={form.title} done={form.done}>
      {!!form.intro && <Text style={s.body}>{form.intro}</Text>}
      {form.questions.map((q) => <Answer key={q.id} q={q} value={answers[q.id] ?? ""} onChange={(v) => setAnswers((a) => ({ ...a, [q.id]: v }))} />)}
      <Sign child={child} button="Send my answers" onSign={(signed_name) => {
        const missing = form.questions.find((q) => q.required && !answers[q.id]?.trim());
        return missing ? Promise.resolve(`Please answer: ${missing.label}`) : save(`forms/${form.id}`, { answers, signed_name });
      }} />
    </Step>
  );
}

function Answer({ q, value, onChange }: { q: Question; value: string; onChange: (v: string) => void }) {
  const label = q.required ? q.label : `${q.label} (optional)`;
  if (q.type === "yes_no") return <Pick label={label} options={[{ value: "yes", label: "Yes" }, { value: "no", label: "No" }]} value={value} onChange={onChange} />;
  if (q.type === "choice") return <Pick label={label} options={q.options} value={value} onChange={onChange} />;
  if (q.type === "date") return <Field label={label} hint="Year, month and day, like 2026-04-12" keyboardType="numbers-and-punctuation" value={value} onChangeText={onChange} />;
  return <Field label={label} multiline={q.type === "long_text"} value={value} onChangeText={onChange} />;
}

/** Signing is typing your full name. */
function Sign({ child, button, onSign }: { child: boolean; button: string; onSign: (name: string) => Promise<string> }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <>
      <Field label={`Your full name, as your signature${child ? " (the parent or guardian)" : ""}`} autoComplete="name" value={name} onChangeText={setName} />
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      <Button title={busy ? "Saving…" : button} disabled={busy || name.trim().length < 2} onPress={async () => { setBusy(true); setError(await onSign(name)); setBusy(false); }} />
    </>
  );
}

const COST_NOTE = {
  checked: "This is an estimate. Your medical aid decides what it pays when the claim reaches it.",
  not_checked: "We haven't checked your benefits with your medical aid yet. You pay whatever it doesn't cover.",
  private: "You pay at the practice by card, cash or EFT.",
  inactive: "Your medical aid says this membership isn't active, so you would pay for the visit yourself. Please phone us if that is wrong.",
};

function Cost({ n, prep, cost, save }: { n: number; prep: Prep; cost: NonNullable<Prep["cost"]>; save: Save }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const line = (what: string, cents: number) => (
    <View style={[s.row, { justifyContent: "space-between" }]}><Text style={[s.body, { flex: 1 }]}>{what}</Text><Text style={s.bold}>{rands(cents)}</Text></View>
  );
  return (
    <Step n={n} title="What the visit costs" done={!!prep.cost_accepted_at} again="Show the cost" open={open} onOpen={() => setOpen(true)}>
      {line(cost.description, cost.fee_cents)}
      {cost.basis === "checked" && line("Your medical aid should pay", cost.aid_cents)}
      {cost.patient_cents !== null && line("You pay", cost.patient_cents)}
      <Text style={s.muted}>{COST_NOTE[cost.basis]} The doctor may add other items during the visit, such as an injection. Those cost extra.</Text>
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      {!prep.cost_accepted_at && <Button title="I agree to this cost" disabled={busy}
        onPress={async () => { setBusy(true); setError(await save("cost", { fee_cents: cost.fee_cents })); setBusy(false); }} />}
    </Step>
  );
}
