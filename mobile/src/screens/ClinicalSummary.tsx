import { useEffect, useState } from "react";
import { Text, View } from "react-native";
import { allergyClash } from "../allergies";
import { TIME_ZONE, api } from "../api";
import { Button, Section, c, s } from "../ui";
import type { ClinicalSummary as Summary, Medicine, Rx } from "../visitFlow";

const day = (iso: string) => new Date(iso.length === 10 ? `${iso}T12:00:00Z` : iso)
  .toLocaleDateString("en-ZA", { day: "numeric", month: "short", year: "numeric", timeZone: TIME_ZONE });
export const rxLine = (r: Rx) => [r.medicine, [r.dose, r.frequency?.toLowerCase()].filter(Boolean).join(" "),
  r.duration ? `for ${r.duration}` : ""].filter(Boolean).join(", ");

/** What came before this visit. "Use again" copies a medicine into today's prescription. */
export default function ClinicalSummary({ patientId, token, onUse }: { patientId: string; token: string; onUse?: (rx: Rx) => void }) {
  const [x, setX] = useState<Summary | null>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Summary>(`/patients/${patientId}/clinical-summary`, {}, token).then((r) => { setX(r); setError(""); })
      .catch(() => setError("The patient's history couldn't be loaded. Open their file before you prescribe."));
  }, [patientId, token]);
  if (error && !x) return <Text style={s.error}>{error}</Text>;
  if (!x) return null;
  const now = x.medicines.filter((m) => m.state !== "past");
  return (
    <Section title="Patient history">
      <Text style={s.body}>{now.length ? `Medicine now: ${now.map((m) => m.prescription.medicine).join(", ")}.` : "No medicine now that we know of."}</Text>
      {x.chronic_conditions.length > 0 && <Text style={s.body}>Chronic conditions: {x.chronic_conditions.join(", ")}.</Text>}
      <Button title={open ? "Hide the history" : "Show medicine, results and visits"} variant="secondary" onPress={() => setOpen(!open)} />
      {open && (<>
        <Text style={s.label}>Medicine</Text>
        {x.medicines.length === 0 && <Text style={s.muted}>None yet.</Text>}
        {x.medicines.map((m) => <MedicineRow key={m.prescription.medicine} m={m} allergies={x.allergies} onUse={onUse} />)}
        <Text style={s.label}>Latest results</Text>
        {x.results.length === 0 && <Text style={s.muted}>None yet.</Text>}
        {x.results.map((r) => (
          <View key={r.id}>
            <Text style={s.body}>{r.title}: <Text style={r.finding === "normal" ? s.body : s.bold}>{r.finding}</Text></Text>
            <Text style={s.muted}>{r.kind === "radiology" ? r.impression
              : r.values.filter((v) => v.flag).map((v) => `${v.name} ${v.value} ${v.unit} (${v.flag})`).join(", ")}</Text>
            <Text style={s.small}>{day(r.taken_on)}{r.reviewed_at ? "" : ", not reviewed yet"}</Text>
          </View>
        ))}
        <Text style={s.label}>Last visits</Text>
        {x.visits.length === 0 && <Text style={s.muted}>This is the first visit here.</Text>}
        {x.visits.map((v) => (
          <View key={v.consultation_id}>
            <Text style={s.body}>{v.diagnoses.map((d) => d.description || d.code).join("; ") || v.reason || "No diagnosis"}</Text>
            <Text style={s.small}>{day(v.seen_on)}, {v.doctor_name}</Text>
          </View>
        ))}
      </>)}
    </Section>
  );
}

function MedicineRow({ m, allergies, onUse }: { m: Medicine; allergies: string[]; onUse?: (rx: Rx) => void }) {
  const [used, setUsed] = useState(false);
  const clash = allergyClash(m.prescription.medicine, allergies);
  const until = m.state === "unknown" ? ", length not written on the script"
    : m.until ? `, ${m.state === "past" ? "until" : "lasts until"} ${day(m.until)}` : "";
  return (
    <View style={{ gap: 4, borderTopWidth: 1, borderTopColor: c.line, paddingTop: 8 }}>
      <Text style={s.bold}>{rxLine(m.prescription)}</Text>
      <Text style={s.small}>{day(m.prescribed_on)}{until}</Text>
      {!!clash && <Text style={s.error}>Allergic to {clash}</Text>}
      {!!onUse && <Button title={used ? "Added" : "Use again"} variant="secondary" onPress={() => { onUse(m.prescription); setUsed(true); }} />}
    </View>
  );
}
