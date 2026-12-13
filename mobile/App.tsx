import {
  AtkinsonHyperlegible_400Regular,
  AtkinsonHyperlegible_700Bold,
  useFonts,
} from "@expo-google-fonts/atkinson-hyperlegible";
import { StatusBar } from "expo-status-bar";
import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Platform, SafeAreaView } from "react-native";
import { api, clearToken, loadMode, loadToken, saveMode, saveToken, type Mode } from "./src/api";
import { getPushToken } from "./src/notifications";
import DoctorHome from "./src/screens/DoctorHome";
import DoctorSignIn from "./src/screens/DoctorSignIn";
import PatientHome from "./src/screens/PatientHome";
import PatientSignIn from "./src/screens/PatientSignIn";
import RoleChoice from "./src/screens/RoleChoice";
import { c, s } from "./src/ui";

export default function App() {
  const [ready, setReady] = useState(false);
  const [mode, setMode] = useState<Mode | null>(null);
  const [token, setToken] = useState<string | null>(null);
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
    if (mode === "patient") {
      // Register this phone so the next sign-in code arrives as a push notification.
      const push = await getPushToken();
      if (push) {
        api("/portal/devices", { method: "POST", body: JSON.stringify({ push_token: push, platform: Platform.OS }) }, t)
          .catch(() => {});
      }
    }
  };

  const signOut = useCallback(async () => {
    if (mode === "patient" && token) {
      const push = await getPushToken();
      if (push) {
        await api("/portal/devices/remove", { method: "POST", body: JSON.stringify({ push_token: push }) }, token)
          .catch(() => {});
      }
    }
    if (mode) await clearToken(mode);
    setToken(null);
    await saveMode(null);
    setMode(null);
  }, [mode, token]);

  if (!ready || !fontsLoaded) return <ActivityIndicator style={{ flex: 1 }} size="large" color={c.jacaranda} />;

  let screen;
  if (!mode) screen = <RoleChoice onChoose={choose} />;
  else if (mode === "patient") {
    screen = token
      ? <PatientHome token={token} onSignOut={signOut} />
      : <PatientSignIn onSignedIn={signedIn} onBack={() => choose(null)} />;
  } else {
    screen = token
      ? <DoctorHome token={token} onSignOut={signOut} />
      : <DoctorSignIn onSignedIn={signedIn} onBack={() => choose(null)} />;
  }

  return (
    <SafeAreaView style={s.screen}>
      <StatusBar style="dark" />
      {screen}
    </SafeAreaView>
  );
}
