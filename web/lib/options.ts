/**
 * Dropdown options shared by every screen, so the same scheme or reason is
 * always spelled the same way (and reports by scheme add up).
 * The phone app keeps a copy in mobile/src/options.ts.
 */

export const MEDICAL_AID_SCHEMES = [
  "Discovery Health", "Bonitas", "Momentum Health", "GEMS", "Medshield", "Bestmed", "Fedhealth",
  "Medihelp", "Polmed", "Profmed", "Sizwe Hosmed", "KeyHealth", "CompCare", "Bankmed", "LA Health",
];

/** Plans for the biggest schemes. Others get a free-text plan. */
export const MEDICAL_AID_PLANS: Record<string, string[]> = {
  "Discovery Health": ["KeyCare", "Smart", "Coastal", "Essential", "Classic", "Executive"],
  Bonitas: ["BonCap", "BonEssential", "BonSave", "BonFit", "BonComprehensive", "Primary", "Standard"],
  "Momentum Health": ["Ingwe", "Evolve", "Custom", "Incentive", "Extender", "Summit"],
  GEMS: ["Tanzanite One", "Beryl", "Ruby", "Emerald Value", "Emerald", "Onyx"],
  Medshield: ["MediCurve", "MediSaver", "MediValue", "MediPlus", "MediBonus"],
  Bestmed: ["Beat 1", "Beat 2", "Beat 3", "Beat 4", "Pace 1", "Pace 2", "Pace 3", "Pace 4", "Rhythm 1", "Rhythm 2"],
  Fedhealth: ["myFED", "flexiFED 1", "flexiFED 2", "flexiFED 3", "flexiFED 4", "maxima"],
};

export const DEPENDANT_CODES = [
  { value: "00", label: "00 Main member" },
  { value: "01", label: "01 Spouse or partner" },
  ...["02", "03", "04", "05", "06", "07", "08", "09"].map((c) => ({ value: c, label: `${c} Child or dependant` })),
];

export const RELATIONSHIPS = ["Spouse or partner", "Parent", "Child", "Sibling", "Grandparent", "Guardian",
  "Caregiver", "Friend", "Other"];

export const SEXES = [
  { value: "female", label: "Female" }, { value: "male", label: "Male" }, { value: "other", label: "Other" },
];

export const VISIT_TYPES = [
  "General consultation", "Follow-up", "Sick child", "Chronic medication repeat", "Script renewal",
  "Sick note", "Results discussion", "Vaccination", "Wound care", "Pap smear", "Medical / insurance exam",
  "Procedure",
];

export const CANCEL_REASONS = ["Patient cancelled", "Rescheduled", "Doctor unavailable", "Duplicate booking",
  "Patient unwell, will rebook", "Other"];

export const CLAIM_REJECTION_REASONS = ["Membership not active", "Benefits exhausted", "Wrong dependant code",
  "ICD-10 code invalid or not PMB", "Pre-authorisation required", "Duplicate claim", "Other"];

export const COMMON_ALLERGIES = ["Penicillin", "Sulphonamides (sulfa)", "NSAIDs (e.g. ibuprofen)", "Aspirin",
  "Codeine", "Latex", "Iodine / contrast", "Eggs", "Peanuts", "Shellfish", "Bee stings"];

export const CHRONIC_CONDITIONS = ["Hypertension (I10)", "Type 2 diabetes (E11)", "Type 1 diabetes (E10)",
  "Asthma (J45)", "COPD (J44)", "HIV (B20)", "Epilepsy (G40)", "Hypothyroidism (E03)", "Hyperlipidaemia (E78)",
  "Heart failure (I50)", "Chronic kidney disease (N18)", "Depression (F32)", "Rheumatoid arthritis (M06)"];

// --- prescriptions ---------------------------------------------------------
export const RX_ROUTES = ["Oral", "Sublingual", "Topical", "Inhaled", "Nasal", "Eye drops", "Ear drops",
  "Intramuscular (IM)", "Intravenous (IV)", "Subcutaneous (SC)", "Rectal", "Vaginal"];

export const RX_FREQUENCIES = ["Once a day", "Twice a day (bd)", "Three times a day (tds)",
  "Four times a day (qid)", "In the morning (mane)", "At night (nocte)", "Every 4 hours", "Every 6 hours",
  "Every 8 hours", "When needed (prn)", "Immediately, once (stat)", "Once a week"];

export const RX_DOSES = ["½ tablet", "1 tablet", "2 tablets", "1 capsule", "2 capsules", "2.5 mL", "5 mL",
  "10 mL", "1 puff", "2 puffs", "1 drop", "2 drops", "Apply thinly"];

export const RX_DURATIONS = ["3 days", "5 days", "7 days", "10 days", "14 days", "1 month", "3 months",
  "6 months (chronic)", "Until finished"];

export const RX_INSTRUCTIONS = ["Take with food", "Take on an empty stomach", "Avoid alcohol",
  "Finish the whole course", "May cause drowsiness"];

export const FOLLOW_UPS = ["None needed", "Only if not better", "In 2 days", "In 1 week", "In 2 weeks",
  "In 1 month", "In 3 months", "In 6 months", "When results are back"];

export const SICK_NOTE_DAYS = [1, 2, 3, 4, 5, 7, 10, 14];
