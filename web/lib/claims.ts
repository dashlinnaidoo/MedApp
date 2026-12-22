import { TIME_ZONE } from "./api";

/** Medical aid claims, as staff send and follow them up themselves. */
export type ClaimStatus = "ready" | "needs_correction" | "submitted" | "pending" | "accepted" | "rejected"
  | "part_paid" | "paid" | "closed";

export type Claim = {
  id: string; invoice_id: string; invoice_number: string; patient_id: string; patient_name: string; scheme: string;
  member_number: string; status: ClaimStatus; service_date: string; claim_deadline: string; claimed_cents: number;
  approved_cents: number | null; scheme_paid_cents: number; outstanding_cents: number; submitted_at: string | null;
  submitted_via: string | null; scheme_reference: string | null; rejection_category: string | null; rejection_label: string;
  rejection_reason: string | null; follow_up_on: string | null; owner_id: string | null; owner_name: string; attempt: number;
  /** Why somebody must look at it now. Empty when nobody has to. */
  attention: string; next_step: string;
};
export type Problem = { code: string; message: string; fix_link: string | null; blocking: boolean };
export type ClaimDetail = Claim & {
  doctor_name: string; dependant_code: string | null; invoice_status: string; icd10_codes: string[];
  lines: { code: string; description: string; quantity: number; unit_cents: number }[]; invoice_total_cents: number; advice: string;
  problems: Problem[]; how_to_claim: string; benefit_check: BenefitCheck | null;
  events: { event: string; status: ClaimStatus; reference: string | null; amount_cents: number | null; note: string;
    actor_name: string; at: string }[];
};
type Count = { count: number; cents: number };
export type ClaimSummary = { attention: number; to_send: Count; waiting: Count; accepted: Count; rejected: Count };
export type Rejection = { value: string; label: string; advice: string };

export type BenefitCheck = {
  id: string; patient_id: string; membership_status: "active" | "suspended" | "ended" | "unknown"; valid_until: string | null;
  benefits: string; covers_cents: number | null; copay_cents: number | null; authorisation_required: boolean;
  authorisation_number: string | null; checked_via: string; reference: string | null; checked_by_name: string; checked_at: string;
};

export const CLAIM_WORDS: Record<ClaimStatus, string> = {
  ready: "Ready to send", needs_correction: "Needs correcting", submitted: "Sent", pending: "With the scheme", accepted: "Accepted",
  rejected: "Rejected", part_paid: "Paid short", paid: "Paid", closed: "Closed",
};

export const SENT_VIA: [string, string][] = [["website", "The scheme's website"], ["software", "Other claims software"],
  ["email", "Email"], ["phone", "Phone"], ["paper", "Paper, by hand or post"], ["other", "Another way"]];

export const MEMBERSHIP: [BenefitCheck["membership_status"], string][] = [["active", "Active"], ["suspended", "Suspended"],
  ["ended", "Ended"], ["unknown", "The scheme couldn't say"]];

/** Today at the practice, as a date field wants it. */
export const practiceDay = () => new Date().toLocaleDateString("en-CA", { timeZone: TIME_ZONE });

/** Cents from what somebody typed in a rand box, or null when it is empty. */
export const cents = (typed: string) => (typed.trim() === "" ? null : Math.round(Number(typed) * 100));
