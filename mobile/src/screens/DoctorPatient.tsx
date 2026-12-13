import { useEffect, useState } from "react";
import { ScrollView, Text, View } from "react-native";
import { api, label, type Appointment, type Patient } from "../api";
import { Button, s } from "../ui";

type Consultation = {
  id: string; status: string; created_at: string; symptoms: string;
  diagnoses: { code: string; description: string }[];
  prescriptions: { medicine: string; dose: string }[];
  vitals: Record<string, number | null>;
};

function age(dob: string) {
  const d = new Date(dob), now = new Date();
  let a = now.getFullYear() - d.getFullYear();
  if (now < new Date(now.getFullYear(), d.getMonth(), d.getDate())) a--;
  return a;
}

/** Quick patient summary for the doctor on the move. Notes are written on
 *  the practice web app, where there's room for the full consultation form. */
export default function DoctorPatient({ token, appointment, role, onBack }: {
  token: string; appointment: Appointment; role: string; onBack: () => void;
}) {
  const [p, setP] = useState<Patient | null>(null);
  const [history, setHistory] = useState<Consultation[]>([]);
  const [status, setStatus] = useState(appointment.status);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Patient>(`/patients/${appointment.patient_id}`, {}, token).then(setP).catch((e) => setError(e.message));
    api<Consultation[]>(`/patients/${appointment.patient_id}/consultations`, {}, token).then(setHistory).catch(() => {});
  }, [appointment.patient_id, token]);

  async function callIn() {
    const next = role === "nurse" ? "with_nurse" : "with_doctor";
    try {
      await api(`/appointments/${appointment.id}/status`, { method: "PATCH", body: JSON.stringify({ status: next }) }, token);
      setStatus(next);
    } catch (e) { setError((e as Error).message); }
  }

  const canCallIn = ["booked", "confirmed", "checked_in", role === "doctor" ? "with_nurse" : ""].includes(status);

  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Text style={s.h1}>{p ? `${p.first_name} ${p.last_name}` : appointment.patient_name}</Text>
      {p && <Text style={s.body}>{age(p.date_of_birth)} years · {p.medical_aid_scheme ?? "Private patient"}</Text>}
      <Text style={s.body}>{appointment.consultation_type} · <Text style={{ fontWeight: "700" }}>{label(status)}</Text></Text>
      {!!error && <Text style={s.error}>{error}</Text>}

      {p && (p.allergies?.length ?? 0) > 0 && (
        <View style={[s.card, { backgroundColor: "#fdecea", borderColor: "#f5c2c0" }]}>
          <Text style={[s.big, { color: "#b42318" }]}>Allergies</Text>
          <Text style={s.body}>{p.allergies!.join(", ")}</Text>
        </View>
      )}
      {p && (p.chronic_conditions?.length ?? 0) > 0 && (
        <View style={s.card}>
          <Text style={s.big}>Chronic conditions</Text>
          <Text style={s.body}>{p.chronic_conditions!.join(", ")}</Text>
        </View>
      )}

      {canCallIn && <Button title={role === "nurse" ? "Call in for vitals" : "Call patient in"} onPress={callIn} />}

      <Text style={s.h2}>Recent visits</Text>
      {history.length === 0 && <Text style={s.body}>No previous consultations.</Text>}
      {history.slice(0, 10).map((c) => (
        <View key={c.id} style={s.card}>
          <Text style={s.big}>{new Date(c.created_at).toLocaleDateString("en-ZA", { day: "numeric", month: "short", year: "numeric" })}</Text>
          {c.diagnoses.map((d) => <Text key={d.code} style={s.body}>{d.code} {d.description}</Text>)}
          {!!c.symptoms && <Text style={[s.body, { color: "#5b6573" }]}>{c.symptoms}</Text>}
          {c.vitals.bp_systolic != null && (
            <Text style={s.body}>BP {c.vitals.bp_systolic}/{c.vitals.bp_diastolic ?? "?"}</Text>
          )}
          {c.prescriptions.map((r, i) => <Text key={i} style={s.body}>Rx {r.medicine} {r.dose}</Text>)}
        </View>
      ))}

      <Text style={[s.body, { color: "#5b6573" }]}>Write consultation notes, diagnoses and prescriptions on the
        practice web app.</Text>
      <Button title="Back" variant="secondary" onPress={onBack} />
    </ScrollView>
  );
}
