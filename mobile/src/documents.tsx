import { File, Paths } from "expo-file-system";
import * as ImagePicker from "expo-image-picker";
import * as Sharing from "expo-sharing";
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Alert, Image, Pressable, Text, View } from "react-native";
import { API_URL, api } from "./api";
import { Button, Field, Section, c, s } from "./ui";

/*
 * Scanning paper documents with the phone camera: medical aid cards,
 * prescriptions and sick notes. Used by patients (their own file) and by
 * doctors and nurses (the patient in front of them).
 */

export type DocKind = "medical_aid_card" | "prescription" | "sick_note";

export type Doc = {
  id: string; patient_id: string; kind: DocKind; title: string; note: string;
  issued_on: string | null; covers_from: string | null; covers_to: string | null;
  content_type: string; size_bytes: number; uploaded_by_name: string; added_by_patient: boolean; created_at: string; can_open: boolean;
};

export const KIND: Record<DocKind, { label: string; scan: string; hint: string }> = {
  medical_aid_card: { label: "Medical aid card", scan: "Scan medical aid card",
    hint: "Lay the card flat on a dark surface. Scan the front, then the back." },
  prescription: { label: "Prescription", scan: "Scan a prescription",
    hint: "For example a script from a specialist or another doctor." },
  sick_note: { label: "Sick note", scan: "Scan a sick note",
    hint: "Keep a copy here so you can send it to your employer at any time." },
};
export const KINDS = Object.keys(KIND) as DocKind[];

const day = (iso: string) =>
  new Date(iso).toLocaleDateString("en-ZA", { day: "numeric", month: "short", year: "numeric" });

export function describe(d: Doc): string {
  if (d.kind === "sick_note" && d.covers_from) {
    return d.covers_to && d.covers_to !== d.covers_from
      ? `Off work ${day(d.covers_from)} to ${day(d.covers_to)}`
      : `Off work ${day(d.covers_from)}`;
  }
  return d.title || (d.issued_on ? `Dated ${day(d.issued_on)}` : `Added ${day(d.created_at)}`);
}

/** Opens the camera (or the photo library) with a crop step, so the result reads like a scan. */
export async function capture(from: "camera" | "library") {
  const options: ImagePicker.ImagePickerOptions = {
    mediaTypes: ["images"], allowsEditing: true, quality: 0.6, base64: true,
  };
  if (from === "camera") {
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    if (!perm.granted) throw new Error("Allow camera access in your phone's settings to scan documents.");
    return ImagePicker.launchCameraAsync(options);
  }
  return ImagePicker.launchImageLibraryAsync(options);
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

export function ScanForm({ kind: initialKind, kinds = KINDS, people, onSave, onDone }: {
  kind?: DocKind;
  /** Which kinds to offer. The patient app scans medical aid cards from "Update my details" instead. */
  kinds?: DocKind[];
  people?: { id: string; first_name: string }[];
  onSave: (body: Record<string, unknown>) => Promise<unknown>;
  onDone: (saved: boolean) => void;
}) {
  const [kind, setKind] = useState<DocKind>(initialKind && kinds.includes(initialKind) ? initialKind : kinds[0]);
  const [forId, setForId] = useState(people?.[0]?.id);
  const [photo, setPhoto] = useState<{ uri: string; base64: string } | null>(null);
  const [side, setSide] = useState("Front");
  const [title, setTitle] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [savedCount, setSavedCount] = useState(0);

  async function take(source: "camera" | "library") {
    setError("");
    try {
      const r = await capture(source);
      const a = r.canceled ? null : r.assets[0];
      if (a?.base64) setPhoto({ uri: a.uri, base64: a.base64 });
    } catch (e) { setError((e as Error).message); }
  }

  async function save() {
    if (!photo) return;
    for (const d of [from, to]) {
      if (d && !ISO_DAY.test(d)) { setError("Write dates like 2026-12-19."); return; }
    }
    setBusy(true); setError("");
    try {
      await onSave({
        kind, for_patient_id: forId, data_base64: photo.base64,
        title: kind === "medical_aid_card" ? side : title,
        covers_from: kind === "sick_note" && from ? from : null,
        covers_to: kind === "sick_note" && (to || from) ? (to || from) : null,
      });
      setSavedCount((n) => n + 1);
      setPhoto(null); setTitle(""); setFrom(""); setTo("");
      // After the front of a card, go straight on to the back.
      if (kind === "medical_aid_card" && side === "Front") setSide("Back");
      else onDone(true);
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  const Chip = ({ on, text, onPress }: { on: boolean; text: string; onPress: () => void }) => (
    <Pressable accessibilityRole="radio" accessibilityState={{ selected: on }} onPress={onPress}
      style={[s.chip, on && s.chipOn]}>
      <Text style={[s.bold, on && { color: "#fff" }]}>{text}</Text>
    </Pressable>
  );

  return (
    <View style={{ gap: 14 }}>
      <Text style={s.label}>What are you scanning?</Text>
      <View style={[s.row, { flexWrap: "wrap" }]}>
        {kinds.map((k) => <Chip key={k} on={k === kind} text={KIND[k].label} onPress={() => setKind(k)} />)}
      </View>
      <Text style={s.muted}>{KIND[kind].hint}</Text>

      {people && people.length > 1 && (
        <>
          <Text style={s.label}>Whose is it?</Text>
          <View style={[s.row, { flexWrap: "wrap" }]}>
            {people.map((p) => <Chip key={p.id} on={p.id === forId} text={p.first_name} onPress={() => setForId(p.id)} />)}
          </View>
        </>
      )}

      {kind === "medical_aid_card" && (
        <View style={s.row}>
          {["Front", "Back"].map((x) => <Chip key={x} on={side === x} text={x} onPress={() => setSide(x)} />)}
        </View>
      )}
      {kind === "prescription" && (
        <Field label="Which doctor wrote it? (optional)" value={title} onChangeText={setTitle} />
      )}
      {kind === "sick_note" && (
        <>
          <Field label="First day off work (optional)" placeholder="2026-12-19" value={from} onChangeText={setFrom}
            keyboardType="numbers-and-punctuation" />
          <Field label="Last day off work (optional)" placeholder="2026-12-20" value={to} onChangeText={setTo}
            keyboardType="numbers-and-punctuation" />
        </>
      )}

      {photo ? (
        <>
          <Image source={{ uri: photo.uri }} accessibilityLabel="The photo you just took"
            style={{ width: "100%", aspectRatio: 1.4, borderRadius: 12, backgroundColor: c.line }} resizeMode="contain" />
          <Text style={s.muted}>Can you read everything clearly? If not, take it again.</Text>
          <Button title={busy ? "Saving…" : `Save ${KIND[kind].label.toLowerCase()}${kind === "medical_aid_card" ? ` (${side.toLowerCase()})` : ""}`}
            onPress={save} disabled={busy} />
          <Button title="Take it again" variant="secondary" onPress={() => take("camera")} disabled={busy} />
        </>
      ) : (
        <>
          <Button title={kind === "medical_aid_card" ? `Scan the ${side.toLowerCase()}` : "Open the camera"}
            onPress={() => take("camera")} />
          <Button title="Choose a photo I already took" variant="secondary" onPress={() => take("library")} />
        </>
      )}
      {savedCount > 0 && !photo && <Text style={s.notice}>Saved. {kind === "medical_aid_card" && side === "Back"
        ? "Now scan the back, or tap Done." : ""}</Text>}
      {!!error && <Text style={s.error}>{error}</Text>}
      <Button title={savedCount > 0 ? "Done" : "Cancel"} variant="quiet" onPress={() => onDone(savedCount > 0)} />
    </View>
  );
}

/** One document in a list, with View and Share. `filePath` is the API path that returns the file. */
export function DocCard({ doc, filePath, token, owner, onRemove }: {
  doc: Doc; filePath: string; token: string; owner?: string; onRemove?: () => void;
}) {
  const [showing, setShowing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const url = `${API_URL}${filePath}`;
  const headers = { Authorization: `Bearer ${token}` };
  const isImage = doc.content_type.startsWith("image/");

  async function download() {
    const ext = doc.content_type === "application/pdf" ? "pdf" : doc.content_type.split("/")[1].replace("jpeg", "jpg");
    const name = `${doc.kind.replace(/_/g, "-")}-${doc.issued_on ?? doc.created_at.slice(0, 10)}.${ext}`;
    return File.downloadFileAsync(url, new File(Paths.cache, name), { headers, idempotent: true });
  }

  async function share() {
    setBusy(true); setError("");
    try {
      const file = await download();
      if (!(await Sharing.isAvailableAsync())) throw new Error("Sharing isn't available on this phone.");
      await Sharing.shareAsync(file.uri, { mimeType: doc.content_type, dialogTitle: `Send ${KIND[doc.kind].label.toLowerCase()}` });
    } catch (e) { setError((e as Error).message || "Couldn't share this document."); }
    setBusy(false);
  }

  async function view() {
    if (isImage) { setShowing(!showing); return; }
    setBusy(true); setError("");
    try {
      const file = await download();
      await file.preview();
    } catch {
      setError("This phone can't open PDFs here. Tap Share to open it in another app.");
    }
    setBusy(false);
  }

  return (
    <Section>
      <Text style={s.bold}>{KIND[doc.kind].label}{owner ? `, ${owner}` : ""}</Text>
      <Text style={s.muted}>{describe(doc)}</Text>
      <Text style={s.small}>Added {day(doc.created_at)} by {doc.uploaded_by_name || "the practice"}</Text>
      {!doc.can_open ? (
        <Text style={s.small}>Only doctors and nurses can open scanned prescriptions.</Text>
      ) : (
        <>
          {showing && isImage && (
            <Image source={{ uri: url, headers }} accessibilityLabel={KIND[doc.kind].label} resizeMode="contain"
              style={{ width: "100%", aspectRatio: 1.4, borderRadius: 10, backgroundColor: c.paper }} />
          )}
          <View style={[s.row, { flexWrap: "wrap" }]}>
            <View style={{ flex: 1, minWidth: 120 }}>
              <Button title={showing ? "Hide" : "View"} variant="secondary" onPress={view} disabled={busy} />
            </View>
            <View style={{ flex: 1, minWidth: 120 }}>
              <Button title={doc.kind === "sick_note" ? "Send a copy" : "Share"} variant="secondary" onPress={share} disabled={busy} />
            </View>
          </View>
        </>
      )}
      {busy && <ActivityIndicator color={c.jacaranda} />}
      {!!error && <Text style={s.error}>{error}</Text>}
      {onRemove && <Button title="Remove" variant="quiet" onPress={() =>
        Alert.alert("Remove this document?", "It will no longer show here.", [
          { text: "Keep it", style: "cancel" },
          { text: "Remove", style: "destructive", onPress: onRemove },
        ])} />}
    </Section>
  );
}

/** Helper for uploads, so screens don't repeat the JSON plumbing. */
export const uploadDoc = (path: string, token: string) => (body: Record<string, unknown>) =>
  api(path, { method: "POST", body: JSON.stringify(body) }, token);

export type CardDetails = {
  medical_aid_scheme: string | null; medical_aid_plan: string | null; medical_aid_number: string | null;
  dependant_code: string | null; member_name: string | null;
};

/**
 * "Scan my medical aid card" on the details form. Takes a photo, saves it to the
 * patient's documents and reads the scheme, plan, member number and dependant
 * code off it. `onRead` fills the form; nothing is saved until the person presses Save.
 */
export function CardScanButton({ path, token, forPatientId, onRead, autoStart = false }: {
  path: string; token: string; forPatientId?: string; onRead: (d: CardDetails) => void;
  /** Open the camera straight away, e.g. from the home screen's "Scan my medical aid card". */
  autoStart?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [read, setRead] = useState(false);
  const [error, setError] = useState("");

  async function scan(from: "camera" | "library") {
    setError(""); setMessage("");
    try {
      const r = await capture(from);
      const a = r.canceled ? null : r.assets[0];
      if (!a?.base64) return;
      setBusy(true);
      const out = await api<{ details: CardDetails | null; message: string }>(path, {
        method: "POST", body: JSON.stringify({ data_base64: a.base64, side: "Front", for_patient_id: forPatientId }),
      }, token);
      setMessage(out.message);
      setRead(!!out.details);
      if (out.details) onRead(out.details);
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  const started = useRef(false);
  useEffect(() => {
    if (autoStart && !started.current) { started.current = true; scan("camera"); }
  }, [autoStart]);

  return (
    <View style={{ gap: 8 }}>
      <Button title={busy ? "Reading your card…" : "Scan my medical aid card"} onPress={() => scan("camera")} disabled={busy} />
      {!busy && <Button title="Use a photo I already took" variant="quiet" onPress={() => scan("library")} />}
      {busy && <ActivityIndicator color={c.jacaranda} />}
      {!!message && <Text style={read ? s.notice : s.muted}>{message}</Text>}
      {!!error && <Text style={s.error}>{error}</Text>}
    </View>
  );
}
