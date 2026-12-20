import { useEffect, useState } from "react";
import { ScrollView, Text, View } from "react-native";
import { PRACTICE_ID, api } from "../api";
import { ensureNotificationPermission, onLoginCode, showCodeNotification } from "../notifications";
import { Button, Field, Header, c, s } from "../ui";

export default function PatientSignIn({ onSignedIn, onBack, onCreate }: {
  onSignedIn: (token: string) => void; onBack: () => void; onCreate: () => void;
}) {
  const [mobile, setMobile] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [devCode, setDevCode] = useState<string | null>(null);

  // Ask for notification permission up front, and fill the code in
  // automatically when the sign-in notification arrives.
  useEffect(() => {
    ensureNotificationPermission();
    return onLoginCode(setCode);
  }, []);

  async function sendCode() {
    setError(""); setBusy(true);
    try {
      const r = await api<{ dev_code?: string | null }>("/portal/login/request-code", {
        method: "POST",
        body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile }),
      });
      // In development the server hands back the code so it can be shown as a
      // notification here. In production it arrives by push or SMS instead.
      // The code is also shown on screen, so a notification problem never blocks sign-in.
      setDevCode(r.dev_code ?? null);
      setSent(true);
      if (r.dev_code) showCodeNotification(r.dev_code);
    } catch (e) {
      setError(`Couldn't send a code: ${(e as Error).message}`);
    } finally { setBusy(false); }
  }

  async function verify() {
    setError(""); setBusy(true);
    try {
      const { access_token } = await api<{ access_token: string }>("/portal/login/verify", {
        method: "POST",
        body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile, code }),
      });
      onSignedIn(access_token);
    } catch (e) {
      setError((e as Error).message);
    } finally { setBusy(false); }
  }

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Header eyebrow="MediFlow" title={sent ? "Enter your code" : "Sign in"}
        subtitle={sent ? "We've sent a 6-digit code. It pops up as a notification and fills in by itself."
          : "No password needed. We'll send a code to your phone."} />
      {!sent ? (
        <>
          <Field label="Cellphone number" keyboardType="phone-pad" value={mobile} onChangeText={setMobile}
            autoComplete="tel" placeholder="082 000 0001" />
          {!!error && <Text style={s.error}>{error}</Text>}
          <Button title={busy ? "Sending…" : "Send me a code"} onPress={sendCode} disabled={!mobile || busy} />
          <View style={{ height: 1, backgroundColor: c.line, marginVertical: 8 }} />
          <Text style={s.body}>New to the practice?</Text>
          <Button title="Create an account" variant="secondary" onPress={onCreate} />
        </>
      ) : (
        <>
          {!!devCode && (
            <Text style={[s.notice, { marginBottom: 12 }]}>
              Demo mode, so no SMS was sent. Your code is {devCode}.{" "}
              <Text style={s.link} onPress={() => setCode(devCode)}>Fill it in</Text>
            </Text>
          )}
          <Field label="Code" keyboardType="number-pad" maxLength={6} value={code} onChangeText={setCode}
            autoComplete="sms-otp" textContentType="oneTimeCode" hint={`Sent to ${mobile}`} />
          {!!error && <Text style={s.error}>{error}</Text>}
          <Button title={busy ? "Signing in…" : "Sign in"} onPress={verify} disabled={code.length !== 6 || busy} />
          <Button title="Send a new code" variant="secondary" onPress={sendCode} disabled={busy} />
          <Button title="Use a different number" variant="quiet" onPress={() => { setSent(false); setCode(""); setDevCode(null); }} />
        </>
      )}
      <Button title="Back" variant="quiet" onPress={onBack} />
    </ScrollView>
  );
}
