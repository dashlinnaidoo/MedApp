import type { Prescription } from "./api";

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

type PaperPractice = { name: string; bhf_practice_number: string | null; address: string | null; phone: string | null;
  email: string | null; vat_number: string | null };

export type ReceiptPaper = {
  number: string; invoice_number: string; invoice_total_cents: number; patient_name: string; account_holder_name: string;
  service_date: string; amount_cents: number; method: string; reference: string | null; received_at: string;
  received_by_name: string; practice: PaperPractice;
};

export type VisitDocument = {
  kind: "invoice" | "prescription" | "certificate"; practice: PaperPractice;
  patient: { first_name: string; last_name: string; date_of_birth: string; id_number: string | null; sex: string | null; address: string | null };
  doctor_name: string; doctor_qualification: string | null; doctor_hpcsa_number: string | null; issued_on: string;
  prescription: { lines: Prescription[]; allergies: string[]; is_copy: boolean } | null;
  certificate: { examined_at: string; fitness: string; days: number; first_day: string; last_day: string; illness: string | null } | null;
  invoice: {
    number: string; account_holder_name: string; medical_aid: string; service_date: string; icd10_codes: string[];
    lines: { code: string; description: string; quantity: number; unit_cents: number }[];
    total_cents: number; paid_cents: number; to_send_cents: number; with_medical_aid_cents: number; owed_cents: number;
  } | null;
};

export type RepeatMedicine = {
  visit_id: string; patient_id: string; patient_name: string; medicine: string; line: string; doctor_name: string;
  prescribed_on: string; repeats_left: number; asked: boolean;
};
export type MyRepeat = {
  id: string; patient_name: string; medicine: string; asked_at: string; status: "requested" | "approved" | "declined" | "visit";
  message: string; decided_at: string | null; visit_id: string; new_visit_id: string | null;
};

/** A repeat request as the doctor sees it. */
export type RepeatRequest = {
  id: string; status: MyRepeat["status"]; patient_id: string; patient_name: string; date_of_birth: string; asked_by_name: string;
  asked_at: string; note: string; line: string; instructions: string; prescribed_on: string; prescribed_by: string;
  repeats_left: number; warnings: string[]; allergies: string[]; chronic_conditions: string[];
  history: { seen_on: string; doctor_name: string; diagnoses: string[]; medicines: string[]; repeat: boolean }[];
  decided_by_name: string; decided_at: string | null; message: string; new_visit_id: string | null;
};

/** A test the doctor is waiting for. */
export type Expected = {
  id: string; patient_id: string; consultation_id: string | null; kind: "lab" | "radiology"; description: string; due_on: string;
  status: "waiting" | "received" | "cancelled"; result_id: string | null;
};

export const repeatsLeft = (n: number) => (n === 0 ? "No repeats left" : `${n} repeat${n > 1 ? "s" : ""} left`);
