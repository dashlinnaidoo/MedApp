export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export const PRACTICE_ID = process.env.NEXT_PUBLIC_PRACTICE_ID ?? "";

export type Appointment = {
  id: string;
  patient_id: string;
  starts_at: string;
  duration_minutes: number;
  consultation_type: string;
  status: string;
  source: string;
  reference: string;
  checked_in_at: string | null;
  patient_name: string;
};

export type QueueEntry = {
  appointment: Appointment;
  patient_name: string;
  estimated_wait_minutes: number | null;
};

const TOKEN_KEY = "mediflow.staffToken";

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  // sessionStorage clears when the browser tab closes, which suits shared
  // reception computers. Tokens also expire after 30 minutes on the server.
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null) {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

export async function api<T>(path: string, init: RequestInit = {}, token = getToken()): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init.headers,
    },
  });
  if (res.status === 401 && typeof window !== "undefined" && token === getToken()) {
    setToken(null);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** Fetches a file (e.g. a scanned document) with the sign-in token and returns it as a Blob. */
export async function apiBlob(path: string, token = getToken()): Promise<Blob> {
  const res = await fetch(`${API_URL}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
  }
  return res.blob();
}

export type DocKind = "medical_aid_card" | "prescription" | "sick_note";

export type PatientDocument = {
  id: string; patient_id: string; kind: DocKind; title: string; note: string;
  issued_on: string | null; covers_from: string | null; covers_to: string | null;
  content_type: string; size_bytes: number; uploaded_by_name: string; added_by_patient: boolean;
  created_at: string; can_open: boolean;
};

// Show times in the practice's time zone, whatever the computer is set to.
export const TIME_ZONE = process.env.NEXT_PUBLIC_TIME_ZONE ?? "Africa/Johannesburg";

export function formatTime(iso: string) {
  return new Date(iso).toLocaleTimeString("en-ZA", { hour: "2-digit", minute: "2-digit", timeZone: TIME_ZONE });
}

export type Role =
  | "doctor" | "receptionist" | "nurse" | "billing_admin" | "practice_manager" | "system_admin";

export type Me = { id: string; practice_id: string; email: string; full_name: string; role: Role };

export type Patient = {
  id: string; first_name: string; last_name: string; date_of_birth: string;
  id_number: string | null; mobile_number: string | null; email: string | null;
  contact_channel: string; proxy_name: string | null; proxy_mobile: string | null;
  guardian_patient_id: string | null; medical_aid_scheme: string | null; medical_aid_plan: string | null;
  medical_aid_number: string | null; dependant_code: string | null;
  allergies: string[]; chronic_conditions: string[]; registered_by_staff: boolean;
};

export type Practitioner = { id: string; full_name: string };

export type Invoice = {
  id: string; number: string; patient_id: string; patient_name: string; status: string;
  icd10_codes: string[]; lines: { code: string; description: string; quantity: number; unit_cents: number }[];
  payments: { id: string; amount_cents: number; method: string; reference: string | null; received_at: string }[];
  total_cents: number; paid_cents: number; balance_cents: number;
  medical_aid_estimate_cents: number; patient_estimate_cents: number; claim_status: string; created_at: string;
};

export type Consultation = {
  id: string; patient_id: string; appointment_id: string | null; status: "draft" | "signed";
  vitals: Record<string, number | null>; symptoms: string; examination: string;
  diagnoses: { code: string; description: string }[];
  procedures: { code: string; description: string; quantity: number }[];
  treatment_plan: string; prescriptions: { medicine: string; dose: string; instructions: string }[];
  follow_up: string; sick_note_days: number | null; practitioner_name: string; version: number; signed_at: string | null; created_at: string;
};

export const CLINICAL: Role[] = ["doctor", "nurse"];
export const FRONT_DESK: Role[] = ["receptionist", "nurse", "doctor", "practice_manager", "system_admin"];
export const CASHIER: Role[] = ["billing_admin", "practice_manager", "receptionist", "system_admin"];

export function rands(cents: number) {
  return `R ${(cents / 100).toLocaleString("en-ZA", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function formatDate(iso: string) {
  return new Date(iso).toLocaleDateString("en-ZA", { day: "numeric", month: "short", year: "numeric", timeZone: TIME_ZONE });
}

export function label(s: string) {
  return nice(s);
}

const NICE: Record<string, string> = {
  receptionist: "Reception", doctor: "Doctor", nurse: "Nurse", billing_admin: "Billing",
  practice_manager: "Practice manager", system_admin: "System admin",
  checked_in: "Waiting", with_nurse: "With nurse", with_doctor: "With doctor", completed: "Seen",
  no_show: "Didn't arrive", patient_app: "Phone app", patient_web: "Web portal", walk_in: "Walk-in",
  sms: "SMS", app: "App", whatsapp: "WhatsApp", in_person: "In person", proxy: "Family member",
};

/** Human wording for enum values (roles, statuses, channels). */
export function nice(s: string) {
  const t = NICE[s] ?? s.replaceAll("_", " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}
