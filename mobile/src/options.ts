/** Dropdown options, kept in step with web/lib/options.ts. */

export const MEDICAL_AID_SCHEMES = [
  "Discovery Health", "Bonitas", "Momentum Health", "GEMS", "Medshield", "Bestmed", "Fedhealth",
  "Medihelp", "Polmed", "Profmed", "Sizwe Hosmed", "KeyHealth", "CompCare", "Bankmed", "LA Health",
];

export const DEPENDANT_CODES = [
  { value: "00", label: "00 Main member" },
  { value: "01", label: "01 Spouse or partner" },
  ...["02", "03", "04", "05", "06", "07", "08", "09"].map((c) => ({ value: c, label: `${c} Child` })),
];

export const PATIENT_VISIT_TYPES = ["General consultation", "Follow-up", "Sick child", "Chronic medication repeat",
  "Sick note", "Results discussion", "Vaccination"];

export const RX_DOSES = ["½ tablet", "1 tablet", "2 tablets", "1 capsule", "5 mL", "10 mL", "1 puff", "2 puffs"];
export const RX_FREQUENCIES = ["Once a day", "Twice a day (bd)", "Three times a day (tds)",
  "Four times a day (qid)", "At night (nocte)", "Every 6 hours", "Every 8 hours", "When needed (prn)",
  "Immediately, once (stat)"];
export const RX_DURATIONS = ["3 days", "5 days", "7 days", "10 days", "14 days", "1 month", "3 months",
  "6 months (chronic)", "Until finished"];
export const FOLLOW_UPS = ["None needed", "Only if not better", "In 2 days", "In 1 week", "In 2 weeks",
  "In 1 month", "In 3 months", "In 6 months", "When results are back"];
export const SICK_NOTE_DAYS = [1, 2, 3, 4, 5, 7, 10, 14];
