/** Everything before the visit: kinds of visit, the waiting list, getting ready. */
import { formatDate, type Appointment } from "./api";

export type VisitType = { id: string; name: string; minutes: number; online: boolean; active: boolean;
  tariff_code: string | null; order: number };
export type PortalVisitType = { name: string; minutes: number; price_cents: number | null };
export type UrgentSlot = { weekday: number; start_time: string; minutes: number };

export type WaitlistOffer = { id: string; practitioner_name: string; starts_at: string; duration_minutes: number; expires_at: string };
export type WaitlistEntry = {
  id: string; patient_id: string; patient_name: string; patient_mobile: string | null; practitioner_id: string | null;
  practitioner_name: string; from_day: string; to_day: string; part_of_day: PartOfDay; visit_type: string; status: string;
  created_at: string; offer: WaitlistOffer | null;
};
export type PartOfDay = "any" | "morning" | "afternoon";
export const PARTS: { value: PartOfDay; label: string }[] = [
  { value: "any", label: "Any time" }, { value: "morning", label: "Morning" }, { value: "afternoon", label: "Afternoon" },
];

/** "22 Dec 2026 to 29 Dec 2026, mornings, with Dr Patel" */
export function waitingFor(e: WaitlistEntry) {
  const days = e.from_day === e.to_day ? formatDate(e.from_day) : `${formatDate(e.from_day)} to ${formatDate(e.to_day)}`;
  const part = e.part_of_day === "any" ? "" : `, ${e.part_of_day}s`;
  return `${days}${part}, with ${e.practitioner_name || "any doctor"}`;
}

export type QuestionType = "text" | "long_text" | "yes_no" | "choice" | "date";
export type Question = { id: string; label: string; type: QuestionType; required: boolean; options: string[] };
export type PracticeForm = { id: string; title: string; intro: string; questions: Question[]; applies_to: "new" | "all";
  active: boolean; version: number };
export type FormResponse = { id: string; title: string; version: number; answers: { question: string; answer: string }[];
  signed_name: string; on_paper: boolean; submitted_at: string };

export type Prep = {
  appointment_id: string; starts_at: string; doctor_name: string; visit_type: string; reference: string;
  practice_name: string; practice_phone: string | null; patient_name: string; for_child: boolean;
  details: Record<PrepField, string | null>;
  can_change_contact_person: boolean; details_confirmed_at: string | null;
  forms: { id: string; title: string; intro: string; questions: Question[]; done: boolean }[];
  consent_at: string | null;
  cost: { code: string; description: string; fee_cents: number; aid_cents: number; patient_cents: number | null;
    basis: "checked" | "not_checked" | "private" | "inactive" } | null;
  cost_accepted_at: string | null; all_done: boolean;
};
export type PrepField = "mobile_number" | "email" | "address" | "proxy_name" | "proxy_mobile" | "proxy_relationship"
  | "medical_aid_scheme" | "medical_aid_plan" | "medical_aid_number" | "dependant_code";

export type ReadyItem = { key: string; label: string; state: "done" | "missing" | "attention" | "not_needed"; detail: string; fix_link: string };
export type Readiness = { ready: boolean; items: ReadyItem[] };
export type VisitReadiness = Readiness & { appointment: Appointment };
export const READY_STATE: Record<ReadyItem["state"], { text: string; pill: string }> = {
  done: { text: "Done", pill: "s-completed" }, missing: { text: "To do", pill: "s-pending" },
  attention: { text: "Check this", pill: "s-overdue" }, not_needed: { text: "Not needed", pill: "" },
};

export type SchemeRule = { id: string; scheme: string; required_documents: string[]; how_to_claim: string; authorisation_note: string };
