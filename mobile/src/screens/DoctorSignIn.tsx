import { useState } from "react";
import { ScrollView, Text } from "react-native";
import { api, type Staff } from "../api";
import { Button, Field, Header, s } from "../ui";

const CLINICAL = ["doctor", "nurse"];

export default function DoctorSignIn({ onSignedIn, onBack }: {
  onSignedIn: (token: string) => void; onBack: () => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfa, setMfa] = useState("");
  const [needMfa, setNeedMfa] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function signIn() {
    setError(""); setBusy(true);
    try {
      const { access_token } = await api<{ access_token: string }>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: email.trim().toLowerCase(), password, mfa_code: mfa || null }),
      });
      const me = await api<Staff>("/auth/me", {}, access_token);
      if (!CLINICAL.includes(me.role)) {
        setError("The phone app is for doctors and nurses. Reception, billing and managers use the practice web app.");
        return;
      }
      onSignedIn(access_token);
    } catch (e) {
      const msg = (e as Error).message;
      if (msg.includes("MFA")) setNeedMfa(true);
      setError(msg);
    } finally { setBusy(false); }
  }

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Header eyebrow="MediFlow for clinicians" title="Staff sign-in" />
      <Field label="Work email" keyboardType="email-address" autoCapitalize="none" autoComplete="email"
        value={email} onChangeText={setEmail} placeholder="doctor@demo.test" />
      <Field label="Password" secureTextEntry value={password} onChangeText={setPassword} autoComplete="password" />
      {needMfa && (
        <Field label="Code from your authenticator app" keyboardType="number-pad" maxLength={6}
          value={mfa} onChangeText={setMfa} />
      )}
      {!!error && <Text style={s.error}>{error}</Text>}
      <Button title={busy ? "Signing in…" : "Sign in"} onPress={signIn} disabled={!email || !password || busy} />
      <Button title="Back" variant="quiet" onPress={onBack} />
    </ScrollView>
  );
}
