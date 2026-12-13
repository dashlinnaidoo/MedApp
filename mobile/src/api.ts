import * as SecureStore from "expo-secure-store";

// Set these in mobile/.env (see .env.example). Expo inlines EXPO_PUBLIC_* at build time.
export const API_URL = process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000";
export const PRACTICE_ID = process.env.EXPO_PUBLIC_PRACTICE_ID ?? "";

const TOKEN_KEY = "mediflow.patientToken";

export type Appointment = {
  id: string;
  patient_id: string;
  starts_at: string;
  consultation_type: string;
  status: string;
  reference: string;
};

export type Patient = { id: string; first_name: string; last_name: string };

// The sign-in token lives in the phone's secure keychain, not plain storage.
export const loadToken = () => SecureStore.getItemAsync(TOKEN_KEY);
export const saveToken = (t: string) => SecureStore.setItemAsync(TOKEN_KEY, t);
export const clearToken = () => SecureStore.deleteItemAsync(TOKEN_KEY);

export async function api<T>(path: string, init: RequestInit = {}, token?: string | null): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(typeof body.detail === "string" ? body.detail : "Something went wrong");
    (err as Error & { status?: number }).status = res.status;
    throw err;
  }
  return body as T;
}
