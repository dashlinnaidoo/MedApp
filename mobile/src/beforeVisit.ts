/** Everything before the visit, kept in step with web/lib/beforeVisit.ts. */

export type VisitType = { name: string; minutes: number; price_cents: number | null };

export type WaitlistEntry = {
  id: string; patient_name: string; practitioner_name: string; from_day: string; to_day: string;
  part_of_day: "any" | "morning" | "afternoon"; visit_type: string;
  offer: { id: string; practitioner_name: string; starts_at: string; expires_at: string } | null;
};

export type Question = { id: string; label: string; type: "text" | "long_text" | "yes_no" | "choice" | "date"; required: boolean; options: string[] };

export type PrepField = "mobile_number" | "email" | "address" | "proxy_name" | "proxy_mobile" | "proxy_relationship"
  | "medical_aid_scheme" | "medical_aid_plan" | "medical_aid_number" | "dependant_code";

export type Prep = {
  starts_at: string; doctor_name: string; visit_type: string; reference: string; practice_name: string; patient_name: string;
  for_child: boolean; details: Record<PrepField, string | null>; can_change_contact_person: boolean; details_confirmed_at: string | null;
  forms: { id: string; title: string; intro: string; questions: Question[]; done: boolean }[];
  consent_at: string | null;
  cost: { description: string; fee_cents: number; aid_cents: number; patient_cents: number | null;
    basis: "checked" | "not_checked" | "private" | "inactive" } | null;
  cost_accepted_at: string | null; all_done: boolean;
};

export const rands = (cents: number) => `R ${(cents / 100).toFixed(2)}`;

/** "30 minutes, R 450.00" */
export const aboutType = (t?: VisitType) =>
  [t?.minutes ? `${t.minutes} minutes` : "", t?.price_cents != null ? rands(t.price_cents) : ""].filter(Boolean).join(", ");
