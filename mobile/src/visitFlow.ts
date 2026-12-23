/** Arrival, waiting and the consultation screen. Same shapes as web/lib/visitFlow.ts. */
import type { Appointment, StaffResult } from "./api";

export type StaffAppointment = Appointment & { nurse_prep?: string | null; holding_up?: string | null };
export type QueueRow = { appointment: StaffAppointment; patient_name: string; estimated_wait_minutes: number; place: number };
export type WaitingNow = { appointment_id: string; patient_name: string; status: string; place: number; minutes: number };

/** "You are next. The wait is about 5 minutes." The time is a guess, and says so. */
export function placeWords(w: { place: number; minutes: number }) {
  const place = w.place === 1 ? "You are next." : `You are number ${w.place} in line.`;
  return `${place} ${w.minutes === 0 ? "The doctor can see you soon." : `The wait is about ${w.minutes} minutes.`}`;
}

export type Rx = { medicine: string; dose: string; frequency?: string; duration?: string; instructions: string;
  route?: string; quantity?: string; repeats?: number };
export type Medicine = { prescription: Rx; prescribed_on: string; until: string | null; state: "current" | "unknown" | "past"; doctor_name: string };
export type ClinicalSummary = {
  allergies: string[]; chronic_conditions: string[];
  visits: { consultation_id: string; seen_on: string; doctor_name: string; reason: string; diagnoses: { code: string; description: string }[] }[];
  medicines: Medicine[];
  results: Pick<StaffResult, "id" | "kind" | "title" | "taken_on" | "finding" | "values" | "impression" | "reviewed_at">[];
};
