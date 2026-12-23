import { useState } from "react";
import { Linking, ScrollView, Text } from "react-native";
import { api } from "../api";
import { Button, Field, Header, Section, s } from "../ui";

type Key = { secret: string; otpauth_uri: string };

/** Shown when the practice requires two-step sign-in and this person doesn't have it yet. */
export default function TwoStepSetup({ token, onDone, onSignOut }: {
  token: string; onDone: (token: string) => void; onSignOut: () => void;
}) {
  const [key, setKey] = useState<Key | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(work: () => Promise<void>) {
    setError(""); setBusy(true);
    try { await work(); }
    catch (e) {
      // The sign-in ran out while they were busy.
      if ((e as { status?: number }).status === 401) { onSignOut(); return; }
      setError((e as Error).message);
    }
    setBusy(false);
  }

  const start = () => run(async () => setKey(await api<Key>("/auth/mfa/setup", { method: "POST" }, token)));
  const confirm = () => run(async () => {
    const r = await api<{ access_token: string }>("/auth/mfa/confirm", {
      method: "POST", body: JSON.stringify({ code }) }, token);
    onDone(r.access_token);
  });
  const openApp = () => Linking.openURL(key!.otpauth_uri)
    .catch(() => setError("We couldn't open an authenticator app. Install one first, or type the key into it."));

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Header eyebrow="MediFlow for the practice team" title="Set up two-step sign-in" />
      <Text style={s.body}>Your practice asks everyone to use two-step sign-in. It keeps patients' records safe even if
        someone finds out your password.</Text>
      {!key && <>
        <Text style={s.body}>First install Google Authenticator or Microsoft Authenticator on this phone.</Text>
        {!!error && <Text style={s.error}>{error}</Text>}
        <Button title="I have the app: next" onPress={start} disabled={busy} />
      </>}
      {key && <>
        <Section title="1. Add MediFlow to the app">
          <Button title="Open my authenticator app" variant="secondary" onPress={openApp} />
          <Text style={s.muted}>Or add an account with this setup key (press and hold to copy it):</Text>
          <Text selectable style={[s.body, s.code]}>{key.secret}</Text>
        </Section>
        <Section title="2. Type the code it shows">
          <Field label="6-digit code" keyboardType="number-pad" autoComplete="one-time-code" maxLength={6}
            value={code} onChangeText={setCode} />
          {!!error && <Text style={s.error}>{error}</Text>}
          <Button title="Turn on two-step sign-in" onPress={confirm} disabled={busy || code.length < 6} />
        </Section>
      </>}
      <Button title="Sign out" variant="quiet" onPress={onSignOut} />
    </ScrollView>
  );
}
