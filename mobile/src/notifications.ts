import Constants from "expo-constants";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import { Platform } from "react-native";

/*
 * Notifications are a convenience, never a requirement: every call here
 * catches its own errors so sign-in keeps working on phones (or Expo Go
 * versions) where the notification module misbehaves. The sign-in screen
 * also shows the demo code on screen.
 */

// Show notifications even while the app is open (e.g. the sign-in code).
try {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldShowBanner: true,
      shouldShowList: true,
      shouldPlaySound: true,
      shouldSetBadge: false,
    }),
  });
} catch (e) {
  console.warn("Notification handler unavailable", e);
}

let ready: Promise<boolean> | null = null;

/** Ask for permission once and set up the Android channel. Resolves false
 *  (never rejects) if notifications can't be used on this phone. */
export function ensureNotificationPermission(): Promise<boolean> {
  ready ??= (async () => {
    if (Platform.OS === "android") {
      try {
        // Some Android phones in Expo Go reject this with a NullPointerException.
        // Notifications still work on the default channel without it.
        await Notifications.setNotificationChannelAsync("default", {
          name: "MediFlow",
          importance: Notifications.AndroidImportance.HIGH,
        });
      } catch (e) {
        console.warn("Couldn't set up the notification channel", e);
      }
    }
    try {
      const current = await Notifications.getPermissionsAsync();
      if (current.granted) return true;
      const asked = await Notifications.requestPermissionsAsync();
      return asked.granted;
    } catch (e) {
      console.warn("Notification permission unavailable", e);
      return false;
    }
  })();
  return ready;
}

/** Show the sign-in code as a notification on this phone.
 *  Returns false if it couldn't be shown; it never throws. */
export async function showCodeNotification(code: string): Promise<boolean> {
  try {
    if (!(await ensureNotificationPermission())) return false;
    await Notifications.scheduleNotificationAsync({
      content: {
        title: "MediFlow sign-in code",
        body: `Your code is ${code}. It expires in 10 minutes.`,
        data: { type: "login_code", code },
      },
      trigger: null, // show now
    });
    return true;
  } catch (e) {
    console.warn("Couldn't show the code notification", e);
    return false;
  }
}

/** Calls back with the code when a sign-in code notification arrives
 *  (local or push), so the code box fills itself in. */
export function onLoginCode(cb: (code: string) => void) {
  try {
    const sub = Notifications.addNotificationReceivedListener((n) => {
      const data = n.request.content.data as { type?: string; code?: string } | undefined;
      if (data?.type === "login_code" && data.code) cb(data.code);
    });
    return () => sub.remove();
  } catch (e) {
    console.warn("Notification listener unavailable", e);
    return () => {};
  }
}

/** Calls back when someone taps "You have a new message", also when that tap started the
 *  app. Each tap counts once. */
export function onConversationTapped(cb: (conversationId: string) => void) {
  const handle = (r: Notifications.NotificationResponse | null) => {
    const data = r?.notification.request.content.data as { type?: string; conversation_id?: string } | undefined;
    if (r?.actionIdentifier !== Notifications.DEFAULT_ACTION_IDENTIFIER) return;
    if (data?.type !== "conversation" || !data.conversation_id) return;
    Notifications.clearLastNotificationResponse();
    cb(data.conversation_id);
  };
  try {
    const sub = Notifications.addNotificationResponseReceivedListener(handle);
    try { handle(Notifications.getLastNotificationResponse()); }
    catch (e) { console.warn("Couldn't read the tapped notification", e); }
    return () => sub.remove();
  } catch (e) {
    console.warn("Notification listener unavailable", e);
    return () => {};
  }
}

/** What a notification from the practice is about, e.g. {type: "visit_summary", consultation_id}. */
export type NoticeData = { type?: string; consultation_id?: string; appointment_id?: string };

/** The same for every other notification: calls back with what it is about. */
export function onNoticeTapped(cb: (data: NoticeData) => void) {
  const handle = (r: Notifications.NotificationResponse | null) => {
    const data = r?.notification.request.content.data as NoticeData | undefined;
    if (r?.actionIdentifier !== Notifications.DEFAULT_ACTION_IDENTIFIER) return;
    if (!data?.type || data.type === "conversation" || data.type === "login_code") return;
    Notifications.clearLastNotificationResponse();
    cb(data);
  };
  try {
    const sub = Notifications.addNotificationResponseReceivedListener(handle);
    try { handle(Notifications.getLastNotificationResponse()); }
    catch (e) { console.warn("Couldn't read the tapped notification", e); }
    return () => sub.remove();
  } catch (e) {
    console.warn("Notification listener unavailable", e);
    return () => {};
  }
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

/** Show a notification on this phone now, e.g. "It's your turn" while the app
 *  is open. Never throws. */
export async function showNotification(title: string, body: string): Promise<boolean> {
  try {
    if (!(await ensureNotificationPermission())) return false;
    await Notifications.scheduleNotificationAsync({ content: { title, body }, trigger: null });
    return true;
  } catch (e) {
    console.warn("Couldn't show the notification", e);
    return false;
  }
}
