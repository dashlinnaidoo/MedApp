import { useEffect, useState } from "react";
import { ActivityIndicator, Image, Pressable, ScrollView, Text, View } from "react-native";
import { PRACTICE_ID, api } from "../api";
import { capture, type CardDetails } from "../documents";
import { onLoginCode, showCodeNotification } from "../notifications";
import { DEPENDANT_CODES, MEDICAL_AID_SCHEMES } from "../options";
import { parseSaId } from "../saId";
import { Button, Field, Header, Pick, Section, c, s } from "../ui";

/*
 * New patients create their own account:
 * 1 phone number, 2 code, 3 details, 4 medical aid card, 5 health basics, 6 consent.
 * Reception only registers patients with no phone, and walk-ins.
 */

type Step = "phone" | "code" | "details" | "medical" | "health" | "consent";
const STEPS: Step[] = ["phone", "code", "details", "medical", "health", "consent"];
type Card = { side: "Front" | "Back"; uri: string; base64: string };

const CHANNELS = [
  { value: "app", label: "This app" }, { value: "sms", label: "SMS" }, { value: "whatsapp", label: "WhatsApp" },
];
const SEXES = [{ value: "female", label: "Female" }, { value: "male", label: "Male" }, { value: "other", label: "Other" }];
const RELATIONSHIPS = ["Spouse or partner", "Parent", "Child", "Brother or sister", "Friend"];
const COMMON_ALLERGIES = ["Penicillin", "Sulpha drugs", "Aspirin", "Ibuprofen (NSAIDs)", "Codeine", "Latex", "Peanuts", "Bee stings"];
const CONDITIONS = ["High blood pressure", "Diabetes", "Asthma", "HIV", "Epilepsy", "High cholesterol", "Heart disease", "Depression"];

export default function PatientSignUp({ onSignedIn, onBack }: {
  onSignedIn: (token: string) => void; onBack: () => void;
}) {
  const [step, setStep] = useState<Step>("phone");
  const [mobile, setMobile] = useState("");
  const [code, setCode] = useState("");
  const [devCode, setDevCode] = useState<string | null>(null);
  const [signupToken, setSignupToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [f, setF] = useState({
    first_name: "", last_name: "", id_number: "", date_of_birth: "", sex: "", email: "", contact_channel: "app",
    medical_aid: "yes", medical_aid_scheme: "", medical_aid_plan: "", medical_aid_number: "", dependant_code: "00",
    main_member: "me", main_member_name: "", main_member_id_number: "",
    proxy_name: "", proxy_mobile: "", proxy_relationship: "",
  });
  const [allergies, setAllergies] = useState<string[]>([]);
  const [conditions, setConditions] = useState<string[]>([]);
  const [cards, setCards] = useState<Card[]>([]);
  const [cardMsg, setCardMsg] = useState("");
  const [consent, setConsent] = useState(false);
  const put = (k: keyof typeof f, v: string) => setF((x) => ({ ...x, [k]: v }));

  useEffect(() => onLoginCode(setCode), []);

  const go = (next: Step) => { setError(""); setStep(next); };
  const back = () => {
    const i = STEPS.indexOf(step);
    if (i <= 0) onBack(); else go(STEPS[i === 2 ? 0 : i - 1]); // from details, back to the number
  };

  async function sendCode() {
    setError(""); setBusy(true);
    try {
      const r = await api<{ dev_code?: string | null }>("/portal/signup/request-code", {
        method: "POST", body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile }),
      });
      setDevCode(r.dev_code ?? null);
      if (r.dev_code) showCodeNotification(r.dev_code);
      go("code");
    } catch (e) { setError(`Couldn't send a code: ${(e as Error).message}`); }
    setBusy(false);
  }

  async function verify() {
    setError(""); setBusy(true);
    try {
      const r = await api<{ existing: boolean; access_token?: string; signup_token?: string }>("/portal/signup/verify", {
        method: "POST", body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile, code }),
      });
      if (r.existing && r.access_token) { onSignedIn(r.access_token); return; } // already a patient: just sign in
      setSignupToken(r.signup_token ?? "");
      go("details");
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  function onIdNumber(v: string) {
    put("id_number", v);
    const info = parseSaId(v);
    if (info) setF((x) => ({ ...x, id_number: v, date_of_birth: info.dateOfBirth, sex: info.sex }));
  }

  async function scanCard(side: "Front" | "Back", from: "camera" | "library") {
    setError(""); setCardMsg("");
    try {
      const r = await capture(from);
      const a = r.canceled ? null : r.assets[0];
      if (!a?.base64) return;
      setCards((cs) => [...cs.filter((x) => x.side !== side), { side, uri: a.uri, base64: a.base64! }]);
      if (side !== "Front") return;
      setBusy(true);
      const out = await api<{ details: CardDetails | null; message: string }>("/portal/signup/read-card", {
        method: "POST", body: JSON.stringify({ data_base64: a.base64, side }),
      }, signupToken);
      setCardMsg(out.message);
      const d = out.details;
      if (d) {
        setF((x) => ({
          ...x,
          medical_aid_scheme: d.medical_aid_scheme ?? x.medical_aid_scheme,
          medical_aid_plan: d.medical_aid_plan ?? x.medical_aid_plan,
          medical_aid_number: d.medical_aid_number ?? x.medical_aid_number,
          dependant_code: d.dependant_code ?? x.dependant_code,
          ...(d.member_name && !`${x.first_name} ${x.last_name}`.toLowerCase().includes((d.member_name.split(" ").pop() ?? "").toLowerCase())
            ? { main_member: "someone", main_member_name: d.member_name } : {}),
        }));
      }
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  function checkDetails() {
    if (!f.first_name.trim() || !f.last_name.trim()) return setError("Please fill in your first name and surname.");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(f.date_of_birth)) return setError("Please type your ID number, or your date of birth as YYYY-MM-DD.");
    if (f.id_number.trim() && !parseSaId(f.id_number)) {
      return setError("That ID number doesn't look right. An SA ID has 13 digits. If you don't have one, leave it empty.");
    }
    go("medical");
  }

  function checkMedical() {
    if (f.medical_aid === "yes" && (!f.medical_aid_scheme || !f.medical_aid_number.trim())) {
      return setError("Please scan your card, or choose your medical aid and type your member number.");
    }
    if (f.medical_aid === "yes" && f.main_member === "someone" && !f.main_member_name.trim()) {
      return setError("Please give the main member's name.");
    }
    go("health");
  }

  async function finish() {
    setError(""); setBusy(true);
    const aid = f.medical_aid === "yes";
    try {
      const { access_token } = await api<{ access_token: string }>("/portal/signup/complete", {
        method: "POST",
        body: JSON.stringify({
          first_name: f.first_name.trim(), last_name: f.last_name.trim(), date_of_birth: f.date_of_birth,
          id_number: f.id_number.replace(/\s/g, "") || null, sex: f.sex || null, email: f.email.trim() || null,
          contact_channel: f.contact_channel,
          medical_aid_scheme: aid ? f.medical_aid_scheme : null, medical_aid_plan: aid ? f.medical_aid_plan || null : null,
          medical_aid_number: aid ? f.medical_aid_number.trim() : null, dependant_code: aid ? f.dependant_code || null : null,
          main_member_name: aid && f.main_member === "someone" ? f.main_member_name.trim() : null,
          main_member_id_number: aid && f.main_member === "someone" ? f.main_member_id_number.trim() || null : null,
          allergies, chronic_conditions: conditions,
          proxy_name: f.proxy_name.trim() || null, proxy_mobile: f.proxy_mobile.trim() || null,
          proxy_relationship: f.proxy_relationship || null,
          popia_consent: consent,
          card_images: aid ? cards.map((x) => ({ side: x.side, data_base64: x.base64 })) : [],
        }),
      }, signupToken);
      onSignedIn(access_token);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  const progress = <Text style={s.small}>Step {STEPS.indexOf(step) - 1} of 4</Text>;
  const toggle = (list: string[], set: (v: string[]) => void, v: string) =>
    set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      {step === "phone" && (<>
        <Header eyebrow="MediFlow" title="Create an account" subtitle="First we check your cellphone number with a code." />
        <Field label="Cellphone number" keyboardType="phone-pad" value={mobile} onChangeText={setMobile}
          autoComplete="tel" placeholder="082 000 0001" />
        {!!error && <Text style={s.error}>{error}</Text>}
        <Button title={busy ? "Sending…" : "Send me a code"} onPress={sendCode} disabled={!mobile || busy} />
      </>)}

      {step === "code" && (<>
        <Header eyebrow="Create an account" title="Enter your code" subtitle={`We sent a 6-digit code to ${mobile}.`} />
        {!!devCode && (
          <Text style={s.notice}>Demo mode, so no SMS was sent. Your code is {devCode}.{" "}
            <Text style={s.link} onPress={() => setCode(devCode)}>Fill it in</Text></Text>
        )}
        <Field label="Code" keyboardType="number-pad" maxLength={6} value={code} onChangeText={setCode}
          autoComplete="sms-otp" textContentType="oneTimeCode" />
        {!!error && <Text style={s.error}>{error}</Text>}
        <Button title={busy ? "Checking…" : "Continue"} onPress={verify} disabled={code.length !== 6 || busy} />
        <Button title="Send a new code" variant="secondary" onPress={sendCode} disabled={busy} />
      </>)}

      {step === "details" && (<>
        <Header eyebrow="Create an account" title="About you" />
        {progress}
        <Field label="First name" value={f.first_name} onChangeText={(v) => put("first_name", v)} autoComplete="given-name" />
        <Field label="Surname" value={f.last_name} onChangeText={(v) => put("last_name", v)} autoComplete="family-name" />
        <Field label="SA ID number" keyboardType="number-pad" value={f.id_number} onChangeText={onIdNumber} maxLength={13}
          hint="Fills in your date of birth. No SA ID? Leave it empty and type your date of birth." />
        <Field label="Date of birth (YYYY-MM-DD)" value={f.date_of_birth} onChangeText={(v) => put("date_of_birth", v)}
          placeholder="1990-04-12" keyboardType="numbers-and-punctuation" />
        <Pick label="Sex" options={SEXES} value={f.sex} onChange={(v) => put("sex", v)} />
        <Field label="Email (optional)" keyboardType="email-address" autoCapitalize="none" value={f.email}
          onChangeText={(v) => put("email", v)} autoComplete="email" />
        <Pick label="Send me reminders and messages by" options={CHANNELS} value={f.contact_channel}
          onChange={(v) => put("contact_channel", v || "app")} />
        {!!error && <Text style={s.error}>{error}</Text>}
        <Button title="Next" onPress={checkDetails} />
      </>)}

      {step === "medical" && (<>
        <Header eyebrow="Create an account" title="Medical aid" />
        {progress}
        <Pick label="Do you have medical aid?" value={f.medical_aid} onChange={(v) => put("medical_aid", v || "yes")}
          options={[{ value: "yes", label: "Yes" }, { value: "no", label: "No, I'll pay myself" }]} />
        {f.medical_aid === "yes" && (<>
          <Section title="Scan your card">
            <Text style={s.muted}>Lay the card flat in good light. We read the details for you to check.</Text>
            {(["Front", "Back"] as const).map((side) => {
              const got = cards.find((x) => x.side === side);
              return (
                <View key={side} style={{ gap: 6 }}>
                  {got && <Image source={{ uri: got.uri }} style={{ width: "100%", aspectRatio: 1.6, borderRadius: 10 }} resizeMode="cover" />}
                  <Button title={got ? `Retake the ${side.toLowerCase()}` : `Scan the ${side.toLowerCase()}`}
                    variant={side === "Front" && !got ? "primary" : "secondary"} disabled={busy}
                    onPress={() => scanCard(side, "camera")} />
                  {!got && <Button title="Use a photo I already took" variant="quiet" onPress={() => scanCard(side, "library")} />}
                </View>
              );
            })}
            {busy && <ActivityIndicator color={c.primary} />}
            {!!cardMsg && <Text style={s.notice}>{cardMsg}</Text>}
          </Section>
          <Pick label="Medical aid" options={MEDICAL_AID_SCHEMES} value={f.medical_aid_scheme}
            onChange={(v) => put("medical_aid_scheme", v)} other />
          <Field label="Plan or option" value={f.medical_aid_plan} onChangeText={(v) => put("medical_aid_plan", v)} />
          <Field label="Member number" value={f.medical_aid_number} onChangeText={(v) => put("medical_aid_number", v)}
            autoCapitalize="characters" />
          <Pick label="Dependant code" options={DEPENDANT_CODES} value={f.dependant_code} onChange={(v) => put("dependant_code", v)} other />
          <Pick label="Whose medical aid is it?" value={f.main_member} onChange={(v) => put("main_member", v || "me")}
            options={[{ value: "me", label: "Mine (I'm the main member)" }, { value: "someone", label: "Someone else's" }]} />
          {f.main_member === "someone" && (<>
            <Field label="Main member's full name" value={f.main_member_name} onChangeText={(v) => put("main_member_name", v)} />
            <Field label="Main member's ID number" keyboardType="number-pad" value={f.main_member_id_number}
              onChangeText={(v) => put("main_member_id_number", v)} maxLength={13} />
          </>)}
        </>)}
        {!!error && <Text style={s.error}>{error}</Text>}
        <Button title="Next" onPress={checkMedical} disabled={busy} />
      </>)}

      {step === "health" && (<>
        <Header eyebrow="Create an account" title="Health basics" subtitle="Optional, but it helps the doctor. You can change it later." />
        {progress}
        <Text style={s.label}>Allergies</Text>
        <View style={[s.row, { flexWrap: "wrap", gap: 8 }]}>
          {COMMON_ALLERGIES.map((a) => (
            <Pressable key={a} accessibilityRole="checkbox" accessibilityState={{ checked: allergies.includes(a) }}
              onPress={() => toggle(allergies, setAllergies, a)} style={[s.chip, allergies.includes(a) && s.chipOn]}>
              <Text style={[s.body, allergies.includes(a) && { color: "#fff" }]}>{a}</Text>
            </Pressable>
          ))}
        </View>
        <Text style={s.label}>Ongoing conditions</Text>
        <View style={[s.row, { flexWrap: "wrap", gap: 8 }]}>
          {CONDITIONS.map((a) => (
            <Pressable key={a} accessibilityRole="checkbox" accessibilityState={{ checked: conditions.includes(a) }}
              onPress={() => toggle(conditions, setConditions, a)} style={[s.chip, conditions.includes(a) && s.chipOn]}>
              <Text style={[s.body, conditions.includes(a) && { color: "#fff" }]}>{a}</Text>
            </Pressable>
          ))}
        </View>
        <Section title="Emergency contact">
          <Field label="Name" value={f.proxy_name} onChangeText={(v) => put("proxy_name", v)} />
          <Field label="Cellphone number" keyboardType="phone-pad" value={f.proxy_mobile} onChangeText={(v) => put("proxy_mobile", v)} />
          <Pick label="Relationship" options={RELATIONSHIPS} value={f.proxy_relationship} onChange={(v) => put("proxy_relationship", v)} other />
        </Section>
        <Button title="Next" onPress={() => go("consent")} />
      </>)}

      {step === "consent" && (<>
        <Header eyebrow="Create an account" title="Your information" />
        {progress}
        <Section>
          <Text style={s.body}>The practice keeps your details, medical aid card and medical records to treat you and to bill
            your medical aid, as the Protection of Personal Information Act (POPIA) allows. Only the practice team sees them,
            and you can ask for a copy or a correction at any time.</Text>
          <Pressable accessibilityRole="checkbox" accessibilityState={{ checked: consent }} onPress={() => setConsent(!consent)}
            style={[s.row, { alignItems: "flex-start", paddingVertical: 6 }]}>
            <View style={{ width: 28, height: 28, borderRadius: 6, borderWidth: 2, borderColor: c.primary, alignItems: "center",
              justifyContent: "center", backgroundColor: consent ? c.primary : c.surface }}>
              {consent && <Text style={{ color: "#fff", fontSize: 18 }}>✓</Text>}
            </View>
            <Text style={[s.body, { flex: 1 }]}>I agree that the practice may process my information for my care and billing.</Text>
          </Pressable>
        </Section>
        {!!error && <Text style={s.error}>{error}</Text>}
        <Button title={busy ? "Creating your account…" : "Create account"} onPress={finish} disabled={!consent || busy} />
      </>)}

      <Button title="Back" variant="quiet" onPress={back} disabled={busy} />
    </ScrollView>
  );
}
