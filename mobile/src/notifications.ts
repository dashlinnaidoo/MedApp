import Constants from "expo-constants";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import { Platform } from "react-native";

// Show notifications even while the app is open (e.g. the sign-in code).
Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

let ready: Promise<boolean> | null = null;

/** Ask for permission once and set up the Android channel. */
export function ensureNotificationPermission(): Promise<boolean> {
  ready ??= (async () => {
    if (Platform.OS === "android") {
      await Notifications.setNotificationChannelAsync("default", {
        name: "MediFlow",
        importance: Notifications.AndroidImportance.HIGH,
      });
    }
    const current = await Notifications.getPermissionsAsync();
    if (current.granted) return true;
    const asked = await Notifications.requestPermissionsAsync();
    return asked.granted;
  })();
  return ready;
}

/** Show the sign-in code as a notification on this phone. */
export async function showCodeNotification(code: string) {
  if (!(await ensureNotificationPermission())) return;
  await Notifications.scheduleNotificationAsync({
    content: {
      title: "MediFlow sign-in code",
      body: `Your code is ${code}. It expires in 10 minutes.`,
      data: { type: "login_code", code },
    },
    trigger: null, // show now
  });
}

/** Calls back with the code when a sign-in code notification arrives
 *  (local or push), so the code box fills itself in. */
export function onLoginCode(cb: (code: string) => void) {
  const sub = Notifications.addNotificationReceivedListener((n) => {
    const data = n.request.content.data as { type?: string; code?: string } | undefined;
    if (data?.type === "login_code" && data.code) cb(data.code);
  });
  return () => sub.remove();
}

/** Expo push token for this phone, or null where remote push isn't available
 *  (simulators, Expo Go on Android, or before `eas init` sets a project id). */
export async function getPushToken(): Promise<string | null> {
  try {
    if (!Device.isDevice || !(await ensureNotificationPermission())) return null;
    const projectId = Constants.expoConfig?.extra?.eas?.projectId ?? Constants.easConfig?.projectId;
    if (!projectId) return null;
    const { data } = await Notifications.getExpoPushTokenAsync({ projectId });
    return data;
  } catch {
    return null;
  }
}
