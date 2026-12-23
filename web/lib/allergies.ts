/** Medicines that belong to an allergy group, kept in step with mobile/src/allergies.ts. */
const ALLERGY_GROUPS: [RegExp, RegExp][] = [
  [/penicillin/i, /penicillin|amoxicillin|ampicillin|augmentin|amoxiclav|cloxacillin|flucloxacillin/i],
  [/sulpha|sulfa/i, /sulfa|sulpha|co-trimoxazole|bactrim|septran|cotrimoxazole/i],
  [/nsaid|ibuprofen/i, /ibuprofen|diclofenac|naproxen|mefenamic|indomethacin|ketoprofen|celecoxib|meloxicam/i],
  [/aspirin/i, /aspirin|disprin|ecotrin/i],
  [/codeine/i, /codeine|myprodol|mybulen|betapyn|syndol/i],
];

/** The recorded allergy this medicine clashes with, or null. */
export function allergyClash(medicine: string, allergies: string[]): string | null {
  if (!medicine.trim()) return null;
  for (const a of allergies) {
    const group = ALLERGY_GROUPS.find(([match]) => match.test(a));
    if ((group && group[1].test(medicine)) || medicine.toLowerCase().includes(a.toLowerCase())) return a;
  }
  return null;
}
