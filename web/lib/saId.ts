/**
 * South African ID numbers: YYMMDD SSSS C A Z (13 digits).
 * SSSS 0000-4999 is female, 5000-9999 male; the last digit is a Luhn check.
 */
export type SaIdInfo = { dateOfBirth: string; sex: "female" | "male" } | null;

export function luhnOk(digits: string): boolean {
  let sum = 0;
  for (let i = 0; i < digits.length; i++) {
    let d = Number(digits[digits.length - 1 - i]);
    if (i % 2 === 1) { d *= 2; if (d > 9) d -= 9; }
    sum += d;
  }
  return sum % 10 === 0;
}

/** Date of birth and sex from a valid SA ID number, or null if it isn't one. */
export function parseSaId(raw: string, today = new Date()): SaIdInfo {
  const id = raw.replace(/\s/g, "");
  if (!/^\d{13}$/.test(id) || !luhnOk(id)) return null;
  const yy = Number(id.slice(0, 2)), mm = Number(id.slice(2, 4)), dd = Number(id.slice(4, 6));
  // A two-digit year in the future means the 1900s.
  const century = 2000 + yy > today.getFullYear() ? 1900 : 2000;
  const d = new Date(Date.UTC(century + yy, mm - 1, dd));
  if (d.getUTCMonth() !== mm - 1 || d.getUTCDate() !== dd) return null;
  return { dateOfBirth: d.toISOString().slice(0, 10), sex: Number(id.slice(6, 10)) < 5000 ? "female" : "male" };
}
