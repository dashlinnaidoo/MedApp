import * as SecureStore from "expo-secure-store";

// Set these in mobile/.env (see .env.example). Expo inlines EXPO_PUBLIC_* at build time.
export const API_URL = process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000";
export const PRACTICE_ID = process.env.EXPO_PUBLIC_PRACTICE_ID ?? "";
export const TIME_ZONE = "Africa/Johannesburg";

export type Mode = "patient" | "doctor";

export type Appointment = {
  id: string;
  patient_id: string;
  practitioner_id: string | null;
  starts_at: string;
  consultation_type: string;
  status: string;
  reference: string;
  patient_name?: string;
};

export type Patient = {
  id: string; first_name: string; last_name: string; date_of_birth: string;
  medical_aid_scheme?: string | null; medical_aid_number?: string | null;
  allergies?: string[]; chronic_conditions?: string[];
};

export type Staff = { id: string; full_name: string; role: string; email: string };

// Tokens live in the phone's secure keychain, not plain storage. Patient and
// doctor sessions are kept apart so a shared phone can't mix them up.
const key = (mode: Mode) => (mode === "patient" ? "mediflow.patientToken" : "mediflow.staffToken");
export const loadToken = (mode: Mode) => SecureStore.getItemAsync(key(mode));
export const saveToken = (mode: Mode, t: string) => SecureStore.setItemAsync(key(mode), t);
export const clearToken = (mode: Mode) => SecureStore.deleteItemAsync(key(mode));

export const loadMode = async () => (await SecureStore.getItemAsync("mediflow.mode")) as Mode | null;
export const saveMode = (m: Mode | null) =>
  m ? SecureStore.setItemAsync("mediflow.mode", m) : SecureStore.deleteItemAsync("mediflow.mode");

export async function api<T>(path: string, init: RequestInit = {}, token?: string | null): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  const body = res.status === 204 ? {} : await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(typeof body.detail === "string" ? body.detail : "Something went wrong");
    (err as Error & { status?: number }).status = res.status;
    throw err;
  }
  return body as T;
}

export const time = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-ZA", { hour: "2-digit", minute: "2-digit", timeZone: TIME_ZONE });

export const label = (s: string) => s.replaceAll("_", " ");
