/** After a visit (see api/app/schemas_checkout.py). */
export type BookAgain = { patient_id: string; practitioner_id: string | null; visit_type: string | null; day: string | null };

export type Bill = {
  state: "being_prepared" | "ready" | "no_charge" | "cancelled" | "other_account"; number: string; total_cents: number;
  to_send_cents: number; with_medical_aid_cents: number; paid_cents: number; owed_cents: number; claim_status: string;
};

export type VisitPaper = { kind: "invoice" | "prescription" | "certificate" | "receipt" | "scan"; id: string; title: string };

export type Checkout = {
  id: string; kind: "visit" | "repeat"; patient_id: string; patient_name: string; doctor_name: string; seen_on: string;
  updated_at: string | null; summary: string;
  medicines: { medicine: string; line: string; instructions: string; repeats: number }[];
  documents: VisitPaper[];
  follow_up: { text: string; due: string | null; booked_for: string | null; book: BookAgain | null } | null;
  bill: Bill;
};

export type RepeatMedicine = {
  visit_id: string; patient_id: string; patient_name: string; medicine: string; line: string; doctor_name: string;
  prescribed_on: string; repeats_left: number; asked: boolean;
};
export type MyRepeat = {
  id: string; patient_name: string; medicine: string; asked_at: string; status: "requested" | "approved" | "declined" | "visit";
  message: string; decided_at: string | null; visit_id: string; new_visit_id: string | null;
};

export const repeatsLeft = (n: number) => (n === 0 ? "No repeats left" : `${n} repeat${n > 1 ? "s" : ""} left`);
