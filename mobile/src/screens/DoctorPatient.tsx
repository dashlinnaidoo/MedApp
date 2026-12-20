import { useEffect, useState } from "react";
import { ScrollView, Text, View } from "react-native";
import { CLINICAL, FLAG_TEXT, api, rangeText, type Appointment, type Patient, type StaffResult } from "../api";
import { DocCard, KINDS, ScanForm, uploadDoc, type Doc } from "../documents";
import { Button, Header, Section, StatusPill, c, s } from "../ui";

type Consultation = {
  id: string; status: string; created_at: string; symptoms: string; practitioner_name: string;
  diagnoses: { code: string; description: string }[];
  prescriptions: { medicine: string; dose: string; frequency?: string; duration?: string }[];
  vitals: Record<string, number | null>;
};

function age(dob: string) {
  const d = new Date(dob), now = new Date();
  let a = now.getFullYear() - d.getFullYear();
  if (now < new Date(now.getFullYear(), d.getMonth(), d.getDate())) a--;
  return a;
}

export default function DoctorPatient({ token, appointment, role, onBack, onConsult }: {
  token: string; appointment: Appointment; role: string; onBack: () => void; onConsult: () => void;
}) {
  const [p, setP] = useState<Patient | null>(null);
  const [history, setHistory] = useState<Consultation[]>([]);
  const [status, setStatus] = useState(appointment.status);
  const [error, setError] = useState("");
  const [docs, setDocs] = useState<Doc[]>([]);
  const [scanning, setScanning] = useState(false);
  const [results, setResults] = useState<StaffResult[]>([]);

  const loadDocs = () =>
    api<Doc[]>(`/patients/${appointment.patient_id}/documents`, {}, token)
      // Lab and radiology reports show with their results below.
      .then((all) => setDocs(all.filter((d) => KINDS.includes(d.kind)))).catch(() => {});

  useEffect(() => {
    loadDocs();
  }, [appointment.patient_id, token]);

  useEffect(() => {
    api<Patient>(`/patients/${appointment.patient_id}`, {}, token).then(setP).catch((e) => setError(e.message));
    if (!CLINICAL.includes(role)) return;
    api<Consultation[]>(`/patients/${appointment.patient_id}/consultations`, {}, token).then(setHistory).catch(() => {});
    api<StaffResult[]>(`/patients/${appointment.patient_id}/results`, {}, token).then(setResults).catch(() => {});
  }, [appointment.patient_id, token, role]);

  async function setTo(next: string) {
    try {
      await api(`/appointments/${appointment.id}/status`, { method: "PATCH", body: JSON.stringify({ status: next }) }, token);
      setStatus(next);
    } catch (e) { setError((e as Error).message); }
  }

  const isNurse = role === "nurse";
  const isClinical = CLINICAL.includes(role);
  // Opened from "Results to review" rather than an appointment: no appointment to act on.
  const fromResults = !appointment.id;
  const notStarted = !fromResults && ["booked", "confirmed"].includes(status);
  const canConsult = isClinical && !fromResults &&
    (!["completed", "cancelled", "no_show"].includes(status) || history.some((h) => h.status === "draft"));

  if (scanning) {
    return (
      <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
        <Header title="Scan a document" subtitle={p ? `For ${p.first_name} ${p.last_name}` : undefined} />
        <ScanForm kind={isClinical ? "prescription" : "medical_aid_card"} onSave={uploadDoc(`/patients/${appointment.patient_id}/documents`, token)}
          onDone={() => { setScanning(false); loadDocs(); }} />
      </ScrollView>
    );
  }

  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title={p ? `${p.first_name} ${p.last_name}` : appointment.patient_name ?? "Patient"}
        subtitle={p ? `${age(p.date_of_birth)} years old, ${p.medical_aid_scheme ?? "private patient"}` : undefined} />
      {!fromResults && <View style={s.row}><StatusPill status={status} /><Text style={s.muted}>{appointment.consultation_type}</Text></View>}
      {!!error && <Text style={s.error}>{error}</Text>}

      {p && (p.allergies?.length ?? 0) > 0 && (
        <Section title="Allergies" tone="alert"><Text style={s.bold}>{p.allergies!.join(", ")}</Text></Section>
      )}
      {p && (p.chronic_conditions?.length ?? 0) > 0 && (
        <Section title="Chronic conditions"><Text style={s.body}>{p.chronic_conditions!.join(", ")}</Text></Section>
      )}

      {notStarted && <Button title="Mark as arrived" variant="secondary" onPress={() => setTo("checked_in")} />}
      {canConsult && (
        <Button title={isNurse ? "Record vitals" : "Open consultation"} onPress={onConsult} />
      )}

      {isClinical && <Text style={s.h2}>Results</Text>}
      {isClinical && results.length === 0 && <Text style={s.muted}>No blood or radiology results yet.</Text>}
      {isClinical && results.slice(0, 8).map((r) => {
        const tone = r.finding === "urgent" ? c.alert : r.finding === "abnormal" ? c.waiting : c.done;
        return (
          <View key={r.id} style={[s.listItem, { borderLeftColor: tone }]}>
            <Text style={s.bold}>{r.title}</Text>
            <Text style={s.small}>{new Date(r.taken_on).toLocaleDateString("en-ZA", { day: "numeric", month: "short", year: "numeric" })}
              {r.provider ? `, ${r.provider}` : ""}{r.reviewed_at ? "" : ", not reviewed yet"}</Text>
            {r.kind === "lab" ? r.values.map((v, i) => (
              <Text key={i} style={[s.body, !!v.flag && { color: c.alert }]}>
                {v.name}: {v.value} {v.unit}{v.flag ? ` (${FLAG_TEXT[v.flag]})` : ""}
                <Text style={s.small}>{rangeText(v.low, v.high) ? `  normal ${rangeText(v.low, v.high)}` : ""}</Text>
              </Text>
            )) : <Text style={s.body}>{r.impression}</Text>}
          </View>
        );
      })}

      <Text style={s.h2}>Scanned documents</Text>
      {docs.length === 0 && <Text style={s.muted}>No medical aid card, outside prescriptions or sick notes scanned yet.</Text>}
      {docs.map((d) => <DocCard key={d.id} doc={d} token={token} filePath={`/documents/${d.id}/file`} />)}
      <Button title="Scan a document" variant="secondary" onPress={() => setScanning(true)} />

      {isClinical && <Text style={s.h2}>Previous visits</Text>}
      {isClinical && history.length === 0 && <Text style={s.muted}>This is the patient&apos;s first visit.</Text>}
      {isClinical && history.slice(0, 10).map((h) => (
        <Section key={h.id} title={new Date(h.created_at).toLocaleDateString("en-ZA", { day: "numeric", month: "long", year: "numeric" })}>
          {h.diagnoses.map((d) => <Text key={d.code} style={s.bold}>{d.description} ({d.code})</Text>)}
          {!!h.symptoms && <Text style={s.muted}>{h.symptoms}</Text>}
          {h.vitals.bp_systolic != null && <Text style={s.body}>Blood pressure {h.vitals.bp_systolic}/{h.vitals.bp_diastolic ?? "?"}</Text>}
          {h.prescriptions.map((r, i) => <Text key={i} style={s.body}>{[r.medicine, r.dose, r.frequency, r.duration].filter(Boolean).join(", ")}</Text>)}
          <Text style={s.small}>{h.practitioner_name}{h.status === "draft" ? ", not signed yet" : ""}</Text>
        </Section>
      ))}
      <Button title="Back to today" variant="quiet" onPress={onBack} />
    </ScrollView>
  );
}
