import {
  AtkinsonHyperlegible_400Regular,
  AtkinsonHyperlegible_700Bold,
  useFonts,
} from "@expo-google-fonts/atkinson-hyperlegible";
import { StatusBar } from "expo-status-bar";
import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, KeyboardAvoidingView, Platform } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { api, clearToken, loadMode, loadToken, saveMode, saveToken, type Mode } from "./src/api";
import { getPushToken } from "./src/notifications";
import DoctorHome from "./src/screens/DoctorHome";
import DoctorSignIn from "./src/screens/DoctorSignIn";
import PatientHome from "./src/screens/PatientHome";
import PatientSignIn from "./src/screens/PatientSignIn";
import PatientSignUp from "./src/screens/PatientSignUp";
import RoleChoice from "./src/screens/RoleChoice";
import { c, s } from "./src/ui";

const DEVICES: Record<Mode, string> = { patient: "/portal/devices", doctor: "/staff-devices" };

export default function App() {
  const [ready, setReady] = useState(false);
  const [mode, setMode] = useState<Mode | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [signingUp, setSigningUp] = useState(false);
  const [fontsLoaded] = useFonts({ AtkinsonHyperlegible_400Regular, AtkinsonHyperlegible_700Bold });

  // Reopen where the user left off: same mode, still signed in if the token is valid.
  useEffect(() => {
    (async () => {
      const m = await loadMode();
      if (m) { setMode(m); setToken(await loadToken(m)); }
      setReady(true);
    })();
  }, []);

  const choose = async (m: Mode | null) => {
    await saveMode(m);
    setMode(m);
    setToken(m ? await loadToken(m) : null);
  };

  const signedIn = async (t: string) => {
    await saveToken(mode!, t);
    setToken(t);
    setSigningUp(false);
    // Register this phone, so patients get their sign-in codes and messages, and staff
    // their urgent and overdue tasks, as push notifications.
    const push = await getPushToken();
    if (push) {
      api(DEVICES[mode!], { method: "POST", body: JSON.stringify({ push_token: push, platform: Platform.OS }) }, t)
        .catch(() => {});
    }
  };

  const signOut = useCallback(async () => {
    if (mode && token) {
      const push = await getPushToken();
      if (push) {
        await api(`${DEVICES[mode]}/remove`, { method: "POST", body: JSON.stringify({ push_token: push }) }, token)
          .catch(() => {});
      }
    }
    if (mode) await clearToken(mode);
    setToken(null);
    await saveMode(null);
    setMode(null);
  }, [mode, token]);

  if (!ready || !fontsLoaded) return <ActivityIndicator style={{ flex: 1 }} size="large" color={c.primary} />;

  let screen;
  if (!mode) screen = <RoleChoice onChoose={choose} />;
  else if (mode === "patient") {
    screen = token
      ? <PatientHome token={token} onSignOut={signOut} />
      : signingUp
        ? <PatientSignUp onSignedIn={signedIn} onBack={() => setSigningUp(false)} />
        : <PatientSignIn onSignedIn={signedIn} onBack={() => choose(null)} onCreate={() => setSigningUp(true)} />;
  } else {
    screen = token
      ? <DoctorHome token={token} onSignOut={signOut} onToken={signedIn} />
      : <DoctorSignIn onSignedIn={signedIn} onBack={() => choose(null)} />;
  }

  // Android draws apps edge to edge, under the status bar and the gesture bar.
  // The safe area keeps every screen clear of both (and of notches), and the
  // keyboard pushes the screen up instead of covering the field being typed in.
  return (
    <SafeAreaProvider>
      <SafeAreaView style={s.screen} edges={["top", "bottom", "left", "right"]}>
        <StatusBar style="dark" />
        <KeyboardAvoidingView style={{ flex: 1 }} behavior="padding">
          {screen}
        </KeyboardAvoidingView>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}
