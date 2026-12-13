import { useState } from "react";
import { ScrollView, Text, TextInput } from "react-native";
import { api, type Staff } from "../api";
import { Button, s } from "../ui";

const CLINICAL = ["doctor", "nurse"];

export default function DoctorSignIn({ onSignedIn, onBack }: {
  onSignedIn: (token: string) => void; onBack: () => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfa, setMfa] = useState("");
  const [needMfa, setNeedMfa] = useState(false);
  const [error, setError] = useState("");

  async function signIn() {
    setError("");
    try {
      const { access_token } = await api<{ access_token: string }>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: email.trim().toLowerCase(), password, mfa_code: mfa || null }),
      });
      const me = await api<Staff>("/auth/me", {}, access_token);
      if (!CLINICAL.includes(me.role)) {
        setError("The phone app is for doctors and nurses. Other staff please use the practice web app.");
        return;
      }
      onSignedIn(access_token);
    } catch (e) {
      const msg = (e as Error).message;
      if (msg.includes("MFA")) setNeedMfa(true);
      setError(msg);
    }
  }

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Text style={s.brand}>MediFlow · Doctors and nurses</Text>
      <Text style={s.h1}>Staff sign-in</Text>
      <Text style={s.label}>Email</Text>
      <TextInput style={s.input} keyboardType="email-address" autoCapitalize="none" autoComplete="email"
        value={email} onChangeText={setEmail} accessibilityLabel="Email" />
      <Text style={s.label}>Password</Text>
      <TextInput style={s.input} secureTextEntry value={password} onChangeText={setPassword}
        accessibilityLabel="Password" autoComplete="password" />
      {needMfa && (
        <>
          <Text style={s.label}>Authenticator app code</Text>
          <TextInput style={s.input} keyboardType="number-pad" maxLength={6} value={mfa} onChangeText={setMfa}
            accessibilityLabel="Authenticator code" />
        </>
      )}
      {!!error && <Text style={s.error}>{error}</Text>}
      <Button title="Sign in" onPress={signIn} disabled={!email || !password} />
      <Button title="Back" variant="secondary" onPress={onBack} />
    </ScrollView>
  );
}
