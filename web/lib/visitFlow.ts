/** Arrival, waiting and the consultation screen. */
import type { BenefitCheck } from "./claims";
import type { Appointment, PatientDocument, Prescription, QueueEntry, Result } from "./api";

export type StaffAppointment = Appointment & { nurse_prep: string | null; holding_up: string | null };
export type QueueRow = QueueEntry & { appointment: StaffAppointment; place: number };
export type Blocker = { key: string; label: string; fix_link: string };

export type WaitingNow = { appointment_id: string; patient_name: string; status: string; place: number; minutes: number };
export type ArriveVisit = { appointment_id: string; patient_name: string; starts_at: string; consultation_type: string;
  practitioner_name: string; here: boolean };
export type Arrival = { state: "checked_in" | "already_here" | "choose"; visits: ArriveVisit[] };

/** "You are next. About 5 minutes." The time is a guess, and says so. */
export function placeWords(w: { place: number; minutes: number }) {
  const place = w.place === 1 ? "You are next." : `You are number ${w.place} in line.`;
  return `${place} ${w.minutes === 0 ? "The doctor can see you soon." : `The wait is about ${w.minutes} minutes.`}`;
}

type WaitStats = { visits: number; average_minutes: number | null; longest_minutes: number | null };
export type WaitRow = { name: string; nurse: WaitStats; doctor: WaitStats };
export type WaitingReport = { nurse: WaitStats; doctor: WaitStats; by_doctor: WaitRow[]; by_hour: WaitRow[] };

export type Medicine = { prescription: Prescription; prescribed_on: string; until: string | null;
  state: "current" | "unknown" | "past"; doctor_name: string };
export type ClinicalSummary = {
  allergies: string[]; chronic_conditions: string[];
  visits: { consultation_id: string; seen_on: string; doctor_name: string; reason: string; diagnoses: { code: string; description: string }[] }[];
  medicines: Medicine[];
  results: Pick<Result, "id" | "kind" | "title" | "taken_on" | "finding" | "values" | "impression" | "reviewed_at">[];
  documents: PatientDocument[]; benefits: BenefitCheck | null;
};

export type Referral = {
  id: string; patient_id: string; consultation_id: string | null; to_name: string; to_speciality: string; reason: string;
  letter: string; status: "draft" | "issued" | "seen" | "closed"; issued_at: string | null; follow_up_on: string | null;
  created_at: string; practitioner_name: string; practitioner_hpcsa_number: string | null; practitioner_qualification: string | null;
};
