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
  practitioner_name?: string;
  called_at?: string | null; called_to?: "nurse" | "doctor" | null; called_by_name?: string | null;
  called_room?: string | null; calendar_path?: string;
};

/** A signed visit as the patient sees it. */
export type Visit = {
  id: string; patient_id: string; patient_name: string; doctor_name: string; seen_on: string; summary: string;
  diagnoses: string[]; sick_note_days: number | null; follow_up: string;
};

export type Patient = {
  id: string; first_name: string; last_name: string; date_of_birth: string;
  medical_aid_scheme?: string | null; medical_aid_number?: string | null;
  allergies?: string[]; chronic_conditions?: string[];
};

export type Staff = { id: string; full_name: string; role: string; email: string;
  /** Two-step sign-in is required and they don't have it yet: nothing else works until they do. */
  must_set_up_mfa?: boolean };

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

export type Task = {
  id: string; kind: string; kind_label: string; title: string; detail: string;
  status: "open" | "in_progress" | "done" | "cancelled"; priority: "urgent" | "high" | "normal" | "low";
  assigned_role: string; assigned_to_id: string | null; assigned_to_name: string; due_at: string | null; overdue: boolean;
  /** Urgent and high priority tasks need a note on what was done. */
  needs_outcome: boolean; patient_id: string | null; patient_name: string; completion_criteria: string;
};

/** Something the practice told the patient. */
export type PortalMessage = { id: string; patient_id: string; patient_name: string; title: string; body: string;
  data: { type?: string; consultation_id?: string; appointment_id?: string }; created_at: string };

/** "Tue 22 Dec, 14:00" */
export const shortWhen = (iso: string) => new Date(iso).toLocaleString("en-ZA", {
  weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: TIME_ZONE });

/** The practice website on the same computer as the API (it runs on port 3000). */
export const WEB_URL = process.env.EXPO_PUBLIC_WEB_URL ?? API_URL.replace(/:\d+$/, ":3000");

export const CLINICAL = ["doctor", "nurse", "system_admin"];

export const time = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-ZA", { hour: "2-digit", minute: "2-digit", timeZone: TIME_ZONE });

export const label = (s: string) => s.replaceAll("_", " ");

// Blood and radiology results.
export type ResultValue = { code?: string; name: string; value: number; unit: string;
  low: number | null; high: number | null; flag: "" | "L" | "H" | "LL" | "HH" };

export type StaffResult = {
  id: string; patient_id: string; patient_name: string; kind: "lab" | "radiology"; title: string; taken_on: string; provider: string;
  values: ResultValue[]; impression: string; finding: "normal" | "abnormal" | "urgent"; comment: string;
  reviewed_at: string | null; released_at: string | null;
};

export type PatientResult = {
  id: string; patient_id: string; patient_name: string; kind: "lab" | "radiology"; title: string;
  taken_on: string; provider: string; values: ResultValue[]; impression: string; has_file: boolean;
  patient_flag: string; patient_flag_label: string; patient_note: string;
};

export const FLAG_TEXT: Record<string, string> = { L: "Low", H: "High", LL: "Very low", HH: "Very high" };

export function rangeText(low: number | null, high: number | null) {
  if (low != null && high != null) return `${low}–${high}`;
  if (high != null) return `under ${high}`;
  if (low != null) return `over ${low}`;
  return "";
}
