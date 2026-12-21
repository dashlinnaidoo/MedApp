import { useEffect, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, Text, View } from "react-native";
import { allergyClash } from "../allergies";
import { api, type Appointment, type Patient } from "../api";
import { ScanForm, uploadDoc, KIND, type Doc } from "../documents";
import { FOLLOW_UPS, RX_DOSES, RX_DURATIONS, RX_FREQUENCIES, SICK_NOTE_DAYS } from "../options";
import { Button, Field, Header, Pick, Section, c, s } from "../ui";

type Code = { code: string; description: string };
type Tariff = { code: string; description: string; amount_cents: number };
type Rx = { medicine: string; dose: string; frequency?: string; duration?: string; instructions: string };
type Consult = {
  id: string; status: "draft" | "signed"; version: number; patient_id: string;
  vitals: Record<string, number | null>; symptoms: string; examination: string;
  diagnoses: Code[]; procedures: { code: string; description: string; quantity: number }[];
  treatment_plan: string; prescriptions: Rx[]; follow_up: string; sick_note_days: number | null; sick_note_from: string | null;
  notes: string; patient_summary: string; bill_to: string | null; billing_note: string; procedures_note: string;
};

const BILL_TO = [
  { value: "medical_aid", label: "Medical aid" },
  { value: "private", label: "Patient pays" },
  { value: "no_charge", label: "No charge" },
];

const isoDaysAgo = (n: number) => {
  const d = new Date(Date.now() - n * 86400000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

// Label, and the lowest and highest value the record accepts (same limits as the server).
const VITALS: [string, string, number, number][] = [
  ["bp_systolic", "BP systolic", 40, 300], ["bp_diastolic", "BP diastolic", 20, 200], ["pulse", "Pulse", 20, 250],
  ["temperature_c", "Temp °C", 30, 45], ["spo2", "Oxygen %", 50, 100], ["resp_rate", "Breaths/min", 4, 80],
  ["weight_kg", "Weight kg", 0.3, 400], ["glucose_mmol", "Glucose mmol/L", 0.5, 50],
];

function vitalProblem(k: string, text: string | undefined): string | null {
  const row = VITALS.find((v) => v[0] === k);
  if (!row || !text || !text.trim()) return null;
  const x = Number(text.replace(",", "."));
  if (Number.isNaN(x)) return "Type a number.";
  return x < row[2] || x > row[3] ? `Must be between ${row[2]} and ${row[3]}.` : null;
}
const DOCTOR_FIELDS = ["vitals", "symptoms", "examination", "diagnoses", "procedures", "treatment_plan",
  "prescriptions", "follow_up", "sick_note_days", "sick_note_from", "notes", "patient_summary", "bill_to",
  "billing_note", "procedures_note"] as const;

export default function Consultation({ token, appointment, role, onBack }: {
  token: string; appointment: Appointment; role: string; onBack: () => void;
}) {
  const [saved, setSaved] = useState<Consult | null>(null);
  const [d, setD] = useState<Consult | null>(null);
  const [vitalsText, setVitalsText] = useState<Record<string, string>>({});
  const [tariffs, setTariffs] = useState<Tariff[]>([]);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Code[]>([]);
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [allergies, setAllergies] = useState<string[] | null>(null);
  // Buttons wait for the last tap to finish, so a double tap can't sign twice.
  const [busy, setBusy] = useState(false);
  const isDoctor = role === "doctor";
  const [scanning, setScanning] = useState(false);
  const [scans, setScans] = useState<Doc[]>([]);

  useEffect(() => {
    api<Consult>("/consultations", { method: "POST", body: JSON.stringify({ appointment_id: appointment.id }) }, token)
      .then((x) => {
        if (isDoctor) api<Doc[]>(`/patients/${x.patient_id}/documents?consultation_id=${x.id}`, {}, token).then(setScans).catch(() => {});
        setSaved(x); setD(x); setVitalsText(Object.fromEntries(Object.entries(x.vitals).map(([k, v]) => [k, v == null ? "" : String(v)]))); })
      .catch((e) => setError(e.message));
    if (isDoctor) api<Tariff[]>("/tariffs", {}, token).then(setTariffs).catch(() => {});
  }, [appointment.id, token, isDoctor]);

  useEffect(() => {
    api<Patient>(`/patients/${appointment.patient_id}`, {}, token).then((p) => setAllergies(p.allergies ?? []))
      .catch(() => setError("Couldn't load the patient's allergies. Check their file before prescribing."));
  }, [appointment.patient_id, token]);

  useEffect(() => {
    if (q.trim().length < 2) { setHits([]); return; }
    const t = setTimeout(() => api<Code[]>(`/icd10?q=${encodeURIComponent(q)}`, {}, token).then(setHits).catch(() => {}), 250);
    return () => clearTimeout(t);
  }, [q, token]);

  if (!d || !saved) {
    return error ? <View style={s.pad}><Text style={s.error}>{error}</Text><Button title="Back" variant="quiet" onPress={onBack} /></View>
      : <ActivityIndicator style={{ flex: 1 }} size="large" color={c.primary} />;
  }

  const signed = saved.status === "signed";
  const set = <K extends keyof Consult>(k: K, v: Consult[K]) => setD({ ...d, [k]: v });

  const run = (fn: () => Promise<unknown>) => async () => {
    if (busy) return;
    setBusy(true);
    try { await fn(); } finally { setBusy(false); }
  };

  async function save(): Promise<boolean> {
    setError(""); setMsg("");
    const bad = VITALS.filter(([k]) => vitalProblem(k, vitalsText[k])).map(([, label]) => label);
    if (bad.length) { setError(`Please check ${bad.join(", ")}: the value is outside the normal limits.`); return false; }
    const vitals = Object.fromEntries(Object.entries(vitalsText)
      .filter(([, v]) => v.trim() !== "" && !Number.isNaN(Number(v.replace(",", "."))))
      .map(([k, v]) => [k, Number(v.replace(",", "."))]));
    const draft = { ...d!, vitals };
    const fields = isDoctor ? DOCTOR_FIELDS : (["vitals", "symptoms"] as const);
    const body: Record<string, unknown> = {};
    for (const f of fields) if (JSON.stringify(draft[f]) !== JSON.stringify(saved![f])) body[f] = draft[f];
    if (Object.keys(body).length === 0) return true;
    if (signed) body.amendment_reason = reason;
    try {
      const x = await api<Consult>(`/consultations/${saved!.id}`, { method: "PATCH", body: JSON.stringify(body) }, token);
      setSaved(x); setD(x); setReason(""); setMsg(`Saved, version ${x.version}.`);
      return true;
    } catch (e) { setError((e as Error).message); return false; }
  }

  async function sign() {
    if (!(await save())) return;
    try {
      const x = await api<Consult>(`/consultations/${saved!.id}/sign`, { method: "POST" }, token);
      setSaved(x); setD(x);
      setMsg("Signed. The patient has their visit summary, and reception can see the notes and bill.");
    } catch (e) { setError((e as Error).message); }
  }

  async function vitalsDone() {
    if (!(await save())) return;
    try {
      await api(`/appointments/${appointment.id}/vitals-done`, { method: "POST" }, token);
      setMsg("Done. The patient is waiting for the doctor, who can see these vitals.");
    } catch (e) { setError((e as Error).message); }
  }

  const loadScans = () => api<Doc[]>(`/patients/${saved!.patient_id}/documents?consultation_id=${saved!.id}`, {}, token)
    .then(setScans).catch(() => {});

  function summaryFromVisit() {
    const x = d!;
    const parts: string[] = [];
    if (x.diagnoses.length) parts.push(`What we found: ${x.diagnoses.map((y) => y.description || y.code).join("; ")}.`);
    if (x.treatment_plan.trim()) parts.push(`What to do: ${x.treatment_plan.trim()}`);
    const meds = x.prescriptions.filter((r) => r.medicine.trim())
      .map((r) => [r.medicine, [r.dose, r.frequency?.toLowerCase()].filter(Boolean).join(" "), r.duration ? `for ${r.duration}` : ""]
        .filter(Boolean).join(", "));
    if (meds.length) parts.push(`Medicine: ${meds.join("; ")}.`);
    if (x.sick_note_days) parts.push(`Sick note: ${x.sick_note_days} day${x.sick_note_days > 1 ? "s" : ""} off work.`);
    if (x.follow_up.trim()) parts.push(`Follow-up: ${x.follow_up.trim()}.`);
    return parts.join("\n");
  }

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Header eyebrow={signed ? "Signed consultation" : isDoctor ? "Consultation" : "Nursing observations"}
        title={appointment.patient_name ?? "Patient"} subtitle={`Version ${saved.version}`} />
      {!!allergies?.length && (
        <Section title="Allergies" tone="alert"><Text style={s.bold}>{allergies.join(", ")}</Text></Section>
      )}

      <Section title={isDoctor && Object.keys(saved.vitals).length ? "Vitals (taken by the nurse)" : "Vitals"}>
        <View style={[s.row, { flexWrap: "wrap" }]}>
          {VITALS.map(([k, label]) => {
            const problem = vitalProblem(k, vitalsText[k]);
            return (
              <View key={k} style={{ width: "47%", gap: 4 }}>
                <Field label={label} keyboardType="decimal-pad" value={vitalsText[k] ?? ""}
                  onChangeText={(v) => setVitalsText({ ...vitalsText, [k]: v })} />
                {!!problem && <Text style={[s.error, { fontSize: 15 }]}>{problem}</Text>}
              </View>
            );
          })}
        </View>
      </Section>
      <Field label="Symptoms and reason for visit" multiline value={d.symptoms} onChangeText={(v) => set("symptoms", v)} />

      {isDoctor && (
        <>
          <Field label="Examination" multiline value={d.examination} onChangeText={(v) => set("examination", v)} />

          <Section title="Diagnosis">
            {d.diagnoses.length === 0 && <Text style={s.muted}>Add at least one ICD-10 diagnosis before signing.</Text>}
            {d.diagnoses.map((dx) => (
              <View key={dx.code} style={[s.row, { justifyContent: "space-between" }]}>
                <Text style={[s.body, { flex: 1 }]}>{dx.description} ({dx.code})</Text>
                <Pressable onPress={() => set("diagnoses", d.diagnoses.filter((x) => x.code !== dx.code))}>
                  <Text style={[s.bold, { color: c.alert }]}>Remove</Text>
                </Pressable>
              </View>
            ))}
            <Field label="Search ICD-10" value={q} onChangeText={setQ} placeholder="e.g. asthma or J45" />
            {hits.map((h) => (
              <Pressable key={h.code} accessibilityRole="button" style={[s.chip, { alignItems: "flex-start" }]}
                onPress={() => { if (!d.diagnoses.some((x) => x.code === h.code)) set("diagnoses", [...d.diagnoses, h]); setQ(""); }}>
                <Text style={s.body}>{h.description} ({h.code})</Text>
              </Pressable>
            ))}
          </Section>

          <Field label="Consultation notes" multiline value={d.notes ?? ""} onChangeText={(v) => set("notes", v)}
            hint="Your notes about this visit. Reception reads them for billing; the patient doesn't see them." />

          <Field label="Treatment plan" multiline value={d.treatment_plan} onChangeText={(v) => set("treatment_plan", v)} />

          <Section title="Prescription">
            {d.prescriptions.map((r, i) => {
              const put = (k: keyof Rx, v: string) => set("prescriptions", d.prescriptions.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
              const clash = allergyClash(r.medicine, allergies ?? []);
              return (
                <View key={i} style={{ gap: 8, paddingBottom: 8, borderBottomWidth: 1, borderBottomColor: c.line }}>
                  <Field label="Medicine and strength" value={r.medicine} onChangeText={(v) => put("medicine", v)} />
                  {!!clash && <Text style={[s.error, { fontWeight: "bold" }]}>Warning: the patient is allergic to {clash}.</Text>}
                  <Pick label="Dose" options={RX_DOSES} value={r.dose} onChange={(v) => put("dose", v)} other />
                  <Pick label="How often" options={RX_FREQUENCIES} value={r.frequency ?? ""} onChange={(v) => put("frequency", v)} other />
                  <Pick label="For how long" options={RX_DURATIONS} value={r.duration ?? ""} onChange={(v) => put("duration", v)} other />
                  <Field label="Extra instructions (optional)" value={r.instructions} onChangeText={(v) => put("instructions", v)} />
                  <Button title="Remove medicine" variant="quiet"
                    onPress={() => set("prescriptions", d.prescriptions.filter((_, j) => j !== i))} />
                </View>
              );
            })}
            <Button title="Add medicine" variant="secondary"
              onPress={() => set("prescriptions", [...d.prescriptions, { medicine: "", dose: "", frequency: "", duration: "", instructions: "" }])} />
          </Section>

          <Section title="Sick note and follow-up">
            <Pick label="Days off work" options={[{ value: "", label: "None" }, ...SICK_NOTE_DAYS.map((n) => ({ value: String(n), label: String(n) }))]}
              value={d.sick_note_days == null ? "" : String(d.sick_note_days)}
              onChange={(v) => set("sick_note_days", v === "" ? null : Number(v))} />
            {!!d.sick_note_days && (
              <Pick label="Off work from" options={[{ value: "", label: "Today" }, { value: isoDaysAgo(1), label: "Yesterday" }]}
                value={d.sick_note_from ?? ""} onChange={(v) => setD({ ...d, sick_note_from: v || null })} />
            )}
            <Pick label="Follow-up" options={FOLLOW_UPS} value={d.follow_up} onChange={(v) => set("follow_up", v)} other />
          </Section>

          <Section title="Scans from this visit">
            <Text style={s.muted}>Photograph the paper prescription and sick note so there is a copy on file.</Text>
            {scans.map((x) => <Text key={x.id} style={s.body}>✓ {KIND[x.kind]?.label ?? x.kind}{x.title ? `, ${x.title}` : ""}</Text>)}
            {scanning ? (
              <ScanForm kinds={["prescription", "sick_note"]}
                onSave={(body) => uploadDoc(`/patients/${saved.patient_id}/documents`, token)({ ...body, consultation_id: saved.id })}
                onDone={() => { setScanning(false); loadScans(); }} />
            ) : (
              <Button title="Scan prescription or sick note" variant="secondary" onPress={() => setScanning(true)} />
            )}
          </Section>

          <Section title="Billing">
            <Pick label="Bill to" options={BILL_TO} value={d.bill_to ?? ""} onChange={(v) => set("bill_to", v || null)} />
            <Field label="Message for reception about billing" multiline value={d.billing_note ?? ""}
              onChangeText={(v) => set("billing_note", v)} placeholder="e.g. chronic benefit, or don't claim" />
            <Field label="Procedures done" multiline value={d.procedures_note ?? ""}
              onChangeText={(v) => set("procedures_note", v)} placeholder="e.g. consultation, ECG, wound dressing" />
            <Text style={s.label}>Price list codes (optional)</Text>
            {d.procedures.map((p, i) => (
              <View key={i} style={[s.row, { justifyContent: "space-between" }]}>
                <Text style={[s.body, { flex: 1 }]}>{p.code} {p.description}</Text>
                <Pressable onPress={() => set("procedures", d.procedures.filter((_, j) => j !== i))}>
                  <Text style={[s.bold, { color: c.alert }]}>Remove</Text>
                </Pressable>
              </View>
            ))}
            <View style={[s.row, { flexWrap: "wrap" }]}>
              {tariffs.filter((t) => !d.procedures.some((p) => p.code === t.code)).map((t) => (
                <Pressable key={t.code} style={s.chip} accessibilityRole="button"
                  onPress={() => set("procedures", [...d.procedures, { code: t.code, description: t.description, quantity: 1 }])}>
                  <Text style={s.small}>+ {t.description}</Text>
                </Pressable>
              ))}
            </View>
          </Section>
          <Section title="Summary for the patient">
            <Text style={s.muted}>Sent to the patient's app when you sign. Left empty, it's made from the diagnosis, treatment, medicine and follow-up.</Text>
            <Field label="Summary" multiline value={d.patient_summary ?? ""} onChangeText={(v) => set("patient_summary", v)} />
            <Button title="Fill in from this visit" variant="quiet" onPress={() => set("patient_summary", summaryFromVisit())} />
          </Section>
        </>
      )}

      {signed && isDoctor && (
        <Field label="Reason for changing a signed record" value={reason} onChangeText={setReason}
          hint="Required. The original stays in the record's history." />
      )}
      {!!error && <Text style={s.error}>{error}</Text>}
      {!!msg && <Text style={[s.bold, { color: c.done }]}>{msg}</Text>}

      {(!signed || isDoctor) && (
        <Button title={signed ? "Save change" : "Save"} variant={isDoctor && !signed ? "secondary" : "primary"}
          onPress={run(save)} disabled={busy || (signed && !reason)} />
      )}
      {isDoctor && !signed && <Button title={busy ? "Working…" : "Sign and finish"} onPress={run(sign)} disabled={busy} />}
      {!isDoctor && !signed && <Button title="Vitals done: send to the doctor" onPress={run(vitalsDone)} disabled={busy} />}
      {!isDoctor && <Text style={s.muted}>The doctor adds the diagnosis, treatment and prescription.</Text>}
      <Button title="Back" variant="quiet" onPress={onBack} />
    </ScrollView>
  );
}
