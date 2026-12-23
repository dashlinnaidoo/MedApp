const CONFIGURED_API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const LOCAL_HOST = /^(localhost|127\.0\.0\.1|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)$/;

/**
 * Where the API is. When the website runs on a computer in the practice and is
 * opened from a phone or tablet on the same Wi-Fi, the API is on that same
 * computer, so use the address the page was opened with. That keeps phones
 * working when the computer's Wi-Fi address changes, without editing .env.local.
 * A real (non-local) API address, as in production, is always used as given.
 */
function apiUrl(): string {
  if (typeof window === "undefined") return CONFIGURED_API;
  try {
    const api = new URL(CONFIGURED_API);
    const page = window.location.hostname;
    if (LOCAL_HOST.test(api.hostname) && LOCAL_HOST.test(page) && api.hostname !== page) {
      api.hostname = page;
      return api.toString().replace(/\/$/, "");
    }
  } catch { /* fall through */ }
  return CONFIGURED_API;
}

export const API_URL = apiUrl();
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
  practitioner_id?: string | null;
  practitioner_name?: string;
  called_at?: string | null; called_to?: "nurse" | "doctor" | null; called_by_name?: string | null;
  called_room?: string | null; has_medical_aid?: boolean; medical_aid_verified?: boolean; calendar_path?: string;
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

/** An API error that remembers the HTTP status, so callers can tell "signed out" (401) from a network blip. */
export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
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
    throw new ApiError(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`, res.status);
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

export type DocKind = "medical_aid_card" | "prescription" | "sick_note" | "lab_report" | "radiology_report";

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

/** "Fri, 25 Dec 2026" for a plain date without a time. */
export function formatDay(day: string) {
  return new Date(`${day}T12:00:00Z`).toLocaleDateString("en-ZA", {
    weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

/** Days a doctor is away. Without a practitioner, the whole practice is closed. */
export type DayOff = { id: string; practitioner_id: string | null; first_day: string; last_day: string; reason: string | null };

export type Role =
  | "doctor" | "receptionist" | "nurse" | "billing_admin" | "practice_manager" | "system_admin";

export type Me = { id: string; practice_id: string; email: string; full_name: string; role: Role;
  hpcsa_number?: string | null; qualification?: string | null;
  mfa_enabled?: boolean;
  /** Two-step sign-in is required and they don't have it yet: nothing else works until they do. */
  must_set_up_mfa?: boolean };
/** Printed on prescriptions, medical certificates and invoices. */
export type Practice = { id: string; name: string; bhf_practice_number: string | null; address: string | null;
  phone: string | null; email: string | null; vat_number: string | null };

export type Patient = {
  id: string; first_name: string; last_name: string; date_of_birth: string; sex: string | null;
  id_number: string | null; mobile_number: string | null; email: string | null; address?: string | null;
  contact_channel: string; proxy_name: string | null; proxy_mobile: string | null; proxy_relationship?: string | null;
  guardian_patient_id: string | null; medical_aid_scheme: string | null; medical_aid_plan: string | null;
  medical_aid_number: string | null; dependant_code: string | null;
  allergies: string[]; chronic_conditions: string[]; registered_by_staff: boolean; popia_consent_at?: string | null;
  medical_aid_verified_at?: string | null; medical_aid_verified_by?: string | null;
  main_member_name?: string | null; main_member_id_number?: string | null;
};

export type Practitioner = { id: string; full_name: string };

export type Invoice = {
  id: string; number: string; patient_id: string; patient_name: string; status: string;
  icd10_codes: string[]; lines: { code: string; description: string; quantity: number; unit_cents: number }[];
  payments: { id: string; amount_cents: number; method: string; reference: string | null; received_at: string }[];
  total_cents: number; paid_cents: number; balance_cents: number;
  /** The part of the balance the medical aid has been asked for and hasn't answered yet. */
  awaiting_medical_aid_cents: number;
  /** Approved, but the practice still has to send the claim. */
  to_send_medical_aid_cents: number;
  /** "not_checked": all of it is claimed, and what the patient pays isn't known yet. */
  estimate_basis: "checked" | "not_checked" | "private";
  medical_aid_estimate_cents: number; patient_estimate_cents: number; claim_status: string; claim_note: string | null; service_date: string; claim_deadline: string; created_at: string;
};

export type Consultation = {
  id: string; patient_id: string; appointment_id: string | null; status: "draft" | "signed";
  vitals: Record<string, number | null>; symptoms: string; examination: string;
  diagnoses: { code: string; description: string }[];
  procedures: { code: string; description: string; quantity: number }[];
  treatment_plan: string; prescriptions: Prescription[];
  follow_up: string; sick_note_days: number | null; sick_note_from: string | null;
  sick_note_fitness: "unfit" | "light_duty"; sick_note_show_diagnosis: boolean; practitioner_name: string;
  practitioner_hpcsa_number: string | null; practitioner_qualification: string | null; version: number; signed_at: string | null; created_at: string;
  notes: string; patient_summary: string; bill_to: BillTo | null; billing_note: string; procedures_note: string;
};

export type BillTo = "medical_aid" | "private" | "no_charge";
export const BILL_TO: Record<BillTo, string> = {
  medical_aid: "Medical aid", private: "Patient pays (private)", no_charge: "No charge",
};

/** A visit the doctor has signed, as reception sees it for billing. */
export type FrontDeskVisit = {
  consultation_id: string; appointment_id: string | null; patient_id: string; patient_name: string; doctor_name: string;
  signed_at: string | null; notes: string; symptoms: string; diagnoses: { code: string; description: string }[];
  procedures: { code: string; description: string; quantity: number }[]; bill_to: BillTo | null; billing_note: string;
  procedures_note: string; sick_note_days: number | null; follow_up: string; medical_aid_scheme: string | null; medical_aid_plan: string | null;
  medical_aid_number: string | null; dependant_code: string | null; medical_aid_verified: boolean; invoice: Invoice | null;
};

/** A signed visit as the patient sees it. */
export type PortalVisit = {
  id: string; patient_id: string; patient_name: string; doctor_name: string; seen_on: string; summary: string;
  diagnoses: string[]; prescriptions: Prescription[]; sick_note_days: number | null; follow_up: string;
};

export type Prescription = {
  medicine: string; dose: string; route?: string; frequency?: string; duration?: string;
  quantity?: string; repeats?: number; instructions: string;
};

/** One line of a prescription, e.g. "Amoxicillin 500mg, 1 capsule oral three times a day for 7 days". */
export function rxLine(r: Prescription) {
  const how = [r.dose, r.route?.toLowerCase(), r.frequency?.toLowerCase()].filter(Boolean).join(" ");
  const parts = [r.medicine, how, r.duration ? `for ${r.duration}` : ""].filter(Boolean);
  return parts.join(", ").replace(", for", " for");
}

// --- blood and radiology results -------------------------------------------
export type LabValue = {
  code: string; name: string; value: number; unit: string;
  low: number | null; high: number | null; flag: "" | "L" | "H" | "LL" | "HH";
};

export type Result = {
  id: string; patient_id: string; kind: "lab" | "radiology"; title: string; taken_on: string;
  provider: string; reference: string; panel: string; values: LabValue[];
  modality: string; body_region: string; laterality: string; radiologist: string;
  report: string; impression: string; finding: "normal" | "abnormal" | "urgent"; comment: string;
  document_id: string | null; created_at: string; reviewed_at: string | null; reviewed_by_name: string; patient_name: string;
  released_at: string | null; patient_flag: string | null; patient_note: string;
};

export type PortalResult = {
  id: string; patient_id: string; patient_name: string; kind: "lab" | "radiology"; title: string;
  taken_on: string; provider: string; values: Omit<LabValue, "code">[]; impression: string; report: string;
  has_file: boolean; released_at: string; patient_flag: string; patient_flag_label: string; patient_note: string;
};

export type Analyte = {
  code: string; name: string; unit: string; low: number | null; high: number | null;
  low_f: number | null; high_f: number | null; low_m: number | null; high_m: number | null; note: string;
};

export type ResultsCatalogue = {
  lab_panels: { name: string; analytes: Analyte[] }[];
  labs: string[]; modalities: string[]; body_regions: string[]; laterality: string[];
  findings: { value: string; label: string }[]; patient_flags: { value: string; label: string }[];
};

/** "3.5–5.1", "< 40", "> 60" */
export function rangeText(low: number | null, high: number | null) {
  if (low != null && high != null) return `${low}–${high}`;
  if (high != null) return `< ${high}`;
  if (low != null) return `> ${low}`;
  return "";
}

export const FLAG_TEXT: Record<string, string> = { L: "Low", H: "High", LL: "Critically low", HH: "Critically high" };

// --- tasks ------------------------------------------------------------------
export type Task = {
  id: string; kind: string; kind_label: string; clinical: boolean; title: string; detail: string;
  status: "open" | "in_progress" | "done" | "cancelled"; priority: "urgent" | "high" | "normal" | "low";
  assigned_role: Role; assigned_to_id: string | null; assigned_to_name: string; due_at: string | null; overdue: boolean;
  /** Urgent and high priority tasks need a note on what was done. */
  needs_outcome: boolean; escalated_at: string | null; patient_id: string | null; patient_name: string;
  appointment_id: string | null; invoice_id: string | null; related_type: string | null; related_id: string | null;
  completion_criteria: string; link: string | null; created_at: string; completed_at: string | null; outcome: string | null;
};
export type TaskDetail = Task & { events: { action: string; actor_name: string; note: string; at: string }[] };
export type TaskSummary = { total: number; mine: number; urgent: number; overdue: number;
  kinds: { kind: string; label: string; count: number }[] };
export type Person = { id: string; full_name: string; role: Role };
/** One line of a visit's history. */
export type Activity = { at: string; what: string; who: string };
/** Something the practice told the patient. */
export type PortalMessage = { id: string; patient_id: string; patient_name: string; title: string; body: string;
  data: { type?: string; consultation_id?: string; appointment_id?: string }; created_at: string };

export const CLINICAL: Role[] = ["doctor", "nurse"];
export const FRONT_DESK: Role[] = ["receptionist", "nurse", "doctor", "practice_manager", "system_admin"];
export const CASHIER: Role[] = ["billing_admin", "practice_manager", "receptionist", "system_admin"];

export function rands(cents: number) {
  return `R ${(cents / 100).toLocaleString("en-ZA", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** "Wed, 23 Dec 2026 at 09:15" */
export function formatWhen(iso: string) {
  const day = new Date(iso).toLocaleDateString("en-ZA", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: TIME_ZONE });
  return `${day} at ${formatTime(iso)}`;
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
  checked_in: "Waiting", with_nurse: "With nurse", ready_for_doctor: "Ready for doctor", with_doctor: "With doctor", completed: "Seen",
  no_show: "Didn't arrive", patient_app: "Phone app", patient_web: "Web portal", walk_in: "Walk-in",
  partially_paid: "Paid short", submitted: "Sent", not_submitted: "Not sent", eft: "EFT",
  sms: "SMS", app: "App", whatsapp: "WhatsApp", in_person: "In person", proxy: "Family member",
};

/** Human wording for enum values (roles, statuses, channels). */
export function nice(s: string) {
  const t = NICE[s] ?? s.replaceAll("_", " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}
