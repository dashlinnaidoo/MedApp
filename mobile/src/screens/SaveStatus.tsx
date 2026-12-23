import { useState } from "react";
import { Text, View } from "react-native";
import { api, time } from "../api";
import type { Clash } from "../notes";
import type { SaveState } from "../useNotes";
import { Button, Field, Section, c, s } from "../ui";
import type { Rx } from "../visitFlow";
import { rxLine } from "./ClinicalSummary";

const BOXES: Record<string, string> = {
  symptoms: "Symptoms", examination: "Examination", diagnoses: "Diagnosis", procedures: "Price list codes",
  treatment_plan: "Treatment plan", prescriptions: "Prescription", follow_up: "Follow-up", sick_note_days: "Days off work",
  sick_note_from: "Off work from", notes: "Consultation notes", patient_summary: "Summary for the patient", bill_to: "Bill to",
  billing_note: "Message about billing", procedures_note: "Procedures done", vitals: "Vitals",
  "vitals.bp_systolic": "BP systolic", "vitals.bp_diastolic": "BP diastolic", "vitals.pulse": "Pulse", "vitals.temperature_c": "Temperature",
  "vitals.resp_rate": "Breaths/min", "vitals.spo2": "Oxygen", "vitals.weight_kg": "Weight", "vitals.height_cm": "Height",
  "vitals.glucose_mmol": "Glucose",
};
const boxName = (field: string) => BOXES[field] ?? label(field);
const label = (x: string) => x.replaceAll("_", " ");
const CHOICES = ["bill_to", "follow_up", "sick_note_from"];

function words(field: string, v: unknown): string {
  if (v == null || v === "" || (Array.isArray(v) && !v.length)) return "(empty)";
  if (field === "prescriptions") return (v as Rx[]).map((r) => rxLine(r) + (r.instructions ? `. ${r.instructions}` : "")).join("\n");
  if (field === "diagnoses" || field === "procedures") return (v as { code: string; description: string }[]).map((d) => `${d.code} ${d.description}`).join("\n");
  if (field === "vitals") return Object.entries(v as Record<string, number | null>).filter(([, x]) => x != null)
    .map(([k, x]) => `${boxName(`vitals.${k}`)} ${x}`).join(", ");
  return typeof v === "string" && field === "bill_to" ? label(v) : String(v);
}

/** One line that stays at the top of the screen: are the notes saved? */
export function SaveLine({ state, unsaved, checkVitals, signed, clashes, left }: { state: SaveState; unsaved: boolean; checkVitals: boolean; signed: boolean; clashes: Clash[]; left: Clash[] }) {
  const wrong = clashes.length > 0 || left.length > 0 || state.kind === "failed" || state.kind === "signed-out";
  const line = clashes.length ? "Not saved: choose which text to keep, at the top of this page."
    : state.kind === "signed-out" ? "Not saved: sign in again at the top of this page."
    : left.length ? "This visit was signed before your text was saved. It is at the top of this page."
    : state.kind === "failed" ? `Not saved. ${state.message}${state.retry ? " Trying again by itself." : ""}`
    : state.kind === "saving" ? "Saving…"
    : signed ? (unsaved ? "This record is signed. Give a reason to save your change." : "")
    : checkVitals ? "Not saved yet: check the numbers under Vitals. Everything else is saved."
    : unsaved ? "Not saved yet" : state.kind === "saved" ? `Saved at ${time(state.at.toISOString())}` : "Notes save by themselves while you type.";
  if (!line) return null;
  return (
    <View accessibilityLiveRegion="polite" style={{ paddingHorizontal: 20, paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: c.line,
      backgroundColor: wrong ? c.alertTint : c.surface }}>
      <Text style={wrong ? s.error : s.muted}>{line}</Text>
    </View>
  );
}

/** Everything that needs a person: another screen changed the same box, or the visit was signed elsewhere. */
export function SaveProblems({ clashes, news, left, onChoose, onDismissNews, onDismissLeft }: {
  clashes: Clash[]; news: string[]; left: Clash[]; onChoose: (clash: Clash, value: unknown) => void;
  onDismissNews: () => void; onDismissLeft: () => void;
}) {
  return (<>
    {clashes.length > 0 && (
      <Section title="These notes were changed on another screen" tone="alert">
        <Text style={s.body}>Both texts are below and nothing is lost. Choose what to keep.</Text>
        {clashes.map((x) => (
          <View key={x.field} style={{ gap: 6 }}>
            <Text style={s.label}>{boxName(x.field)}</Text>
            <Text style={s.small}>Typed on this phone</Text>
            <Text selectable style={s.body}>{words(x.field, x.mine)}</Text>
            <Button title="Keep this phone's" variant="secondary" onPress={() => onChoose(x, x.mine)} />
            <Text style={s.small}>Saved from the other screen</Text>
            <Text selectable style={s.body}>{words(x.field, x.theirs)}</Text>
            <Button title="Keep the other screen's" variant="secondary" onPress={() => onChoose(x, x.theirs)} />
            {typeof x.mine === "string" && typeof x.theirs === "string" && !!x.mine && !!x.theirs && !CHOICES.includes(x.field)
              && <Button title="Keep both, one under the other" variant="secondary" onPress={() => onChoose(x, `${x.theirs}\n${x.mine}`)} />}
          </View>
        ))}
      </Section>
    )}
    {left.length > 0 && (
      <Section title="This visit was signed before your text was saved" tone="alert">
        <Text style={s.body}>What you typed here isn&apos;t in the signed record. Copy what you need, so the doctor can add it as an amendment.</Text>
        {left.map((x, i) => (
          <View key={i}><Text style={s.label}>{boxName(x.field)}</Text><Text selectable style={s.body}>{words(x.field, x.mine)}</Text></View>
        ))}
        <Button title="I don't need this text any more" variant="quiet" onPress={onDismissLeft} />
      </Section>
    )}
    {news.length > 0 && clashes.length === 0 && (
      <View style={{ gap: 4 }}>
        <Text style={s.notice}>Changed on another screen and now shown here: {news.map(boxName).join(", ")}. Your own changes were kept too.</Text>
        <Button title="Got it" variant="quiet" onPress={onDismissNews} />
      </View>
    )}
  </>);
}

/** Staff sign-ins run out after a while. Signing in here keeps what was typed. */
export function SignInAgain({ email, onToken }: { email: string; onToken: (token: string) => void }) {
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit() {
    setBusy(true); setError("");
    try {
      const { access_token } = await api<{ access_token: string }>("/auth/login", {
        method: "POST", body: JSON.stringify({ email, password, mfa_code: code || null }) });
      onToken(access_token);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <Section title="You have been signed out" tone="alert">
      <Text style={s.body}>What you typed is still on this page. Sign in again as {email} to save it.</Text>
      <Field label="Password" secureTextEntry autoComplete="current-password" value={password} onChangeText={setPassword} />
      <Field label="Code from your authenticator app (if you use one)" keyboardType="number-pad" value={code} onChangeText={setCode} />
      {!!error && <Text style={s.error}>{error}</Text>}
      <Button title={busy ? "Signing in…" : "Sign in and save"} onPress={submit} disabled={busy || !password} />
    </Section>
  );
}
