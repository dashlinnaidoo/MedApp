import { useEffect, useState } from "react";
import { Text, TextInput, View } from "react-native";
import { PRACTICE_ID, api } from "../api";
import { ensureNotificationPermission, onLoginCode, showCodeNotification } from "../notifications";
import { Button, s } from "../ui";

export default function PatientSignIn({ onSignedIn, onBack }: {
  onSignedIn: (token: string) => void; onBack: () => void;
}) {
  const [mobile, setMobile] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  // Ask for notification permission up front, and fill the code in
  // automatically when the sign-in notification arrives.
  useEffect(() => {
    ensureNotificationPermission();
    return onLoginCode(setCode);
  }, []);

  async function sendCode() {
    setError("");
    try {
      const r = await api<{ dev_code?: string | null }>("/portal/login/request-code", {
        method: "POST",
        body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile }),
      });
      // In development the server hands back the code so it can be shown as a
      // notification here. In production it arrives by push or SMS instead.
      if (r.dev_code) await showCodeNotification(r.dev_code);
      setSent(true);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function verify() {
    setError("");
    try {
      const { access_token } = await api<{ access_token: string }>("/portal/login/verify", {
        method: "POST",
        body: JSON.stringify({ practice_id: PRACTICE_ID, mobile_number: mobile, code }),
      });
      onSignedIn(access_token);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <View style={s.pad}>
      <Text style={s.brand}>MediFlow · Patient</Text>
      <Text style={s.h1}>Sign in</Text>
      {!sent ? (
        <>
          <Text style={s.label}>Your cellphone number</Text>
          <TextInput style={s.input} keyboardType="phone-pad" value={mobile} onChangeText={setMobile}
            accessibilityLabel="Cellphone number" autoComplete="tel" />
          {!!error && <Text style={s.error}>{error}</Text>}
          <Button title="Send me a code" onPress={sendCode} disabled={!mobile} />
        </>
      ) : (
        <>
          <Text style={s.body}>We&apos;ve sent you a 6-digit code. It shows as a notification on this phone,
            or by SMS. It fills in below by itself when the notification arrives.</Text>
          <Text style={s.label}>Code</Text>
          <TextInput style={s.input} keyboardType="number-pad" maxLength={6} value={code}
            onChangeText={setCode} accessibilityLabel="Sign-in code" autoComplete="sms-otp"
            textContentType="oneTimeCode" />
          {!!error && <Text style={s.error}>{error}</Text>}
          <Button title="Sign in" onPress={verify} disabled={code.length !== 6} />
          <Button title="Send a new code" variant="secondary" onPress={sendCode} />
          <Button title="Use a different number" variant="secondary" onPress={() => { setSent(false); setCode(""); }} />
        </>
      )}
      <Button title="Back" variant="secondary" onPress={onBack} />
    </View>
  );
}
