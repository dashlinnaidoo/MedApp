/**
 * Comparing two copies of the notes. The phone app keeps the same file in mobile/src/notes.ts.
 *
 * "base" is what this screen started from, "mine" is what was typed here, and "theirs" is what
 * another screen saved in the meantime. Boxes changed on one side only are combined. A box that
 * was changed on both sides is a clash, and a person chooses: nothing is dropped by itself.
 */
export type Notes = { id: string; status: string; version: number; vitals: Record<string, number | null> };
export type Limits = Record<string, readonly [number, number]>;
/** A box that both screens changed. Each vital sign counts as its own box, e.g. "vitals.pulse". */
export type Clash = { field: string; mine: unknown; theirs: unknown };

const get = (n: Notes, field: string) => (n as unknown as Record<string, unknown>)[field];
const number = (v: unknown) => (typeof v === "number" && !Number.isNaN(v) ? v : null);
export const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** The value of one box, by its field name or as "vitals.pulse". */
export const boxOf = (n: Notes, field: string) =>
  (field.startsWith("vitals.") ? number(n.vitals[field.slice(7)]) : get(n, field));

export function merge<T extends Notes>(base: T, mine: T, theirs: T, fields: readonly string[]): { merged: T; clashes: Clash[] } {
  const merged: Record<string, unknown> = { ...theirs };
  const clashes: Clash[] = [];
  const pick = (field: string, b: unknown, m: unknown, t: unknown) => {
    if (same(m, b)) return t;
    if (!same(t, b) && !same(m, t)) clashes.push({ field, mine: m, theirs: t });
    return m;
  };
  for (const f of fields) {
    if (f !== "vitals") { merged[f] = pick(f, get(base, f), get(mine, f), get(theirs, f)); continue; }
    const vitals: Record<string, number | null> = {};
    for (const k of new Set([...Object.keys(theirs.vitals), ...Object.keys(mine.vitals)])) {
      vitals[k] = number(pick(`vitals.${k}`, number(base.vitals[k]), number(mine.vitals[k]), number(theirs.vitals[k])));
    }
    merged.vitals = vitals;
  }
  return { merged: merged as T, clashes };
}

/** Vital signs that can't be saved yet: half typed ("12" on the way to "120") or a typing mistake. */
export function badVitals(v: Record<string, number | null>, limits: Limits): string[] {
  const bad = Object.keys(limits).filter((k) => {
    const x = number(v[k]);
    return x !== null && (x < limits[k][0] || x > limits[k][1]);
  });
  const high = number(v.bp_systolic), low = number(v.bp_diastolic);
  if (high !== null && low !== null && low >= high) bad.push("bp_systolic", "bp_diastolic");
  return [...new Set(bad)];
}

/** What to send: the boxes that differ. A vital sign that can't be saved keeps its last saved value. */
export function changes<T extends Notes>(saved: T, draft: T, fields: readonly string[], limits: Limits): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  for (const f of fields) {
    if (f !== "vitals") { if (!same(get(draft, f), get(saved, f))) body[f] = get(draft, f); continue; }
    const wrong = badVitals(draft.vitals, limits);
    const next: Record<string, number> = {};
    let differs = false;
    for (const k of new Set([...Object.keys(saved.vitals), ...Object.keys(draft.vitals)])) {
      const was = number(saved.vitals[k]), now = wrong.includes(k) ? was : number(draft.vitals[k]);
      if (now !== was) differs = true;
      if (now !== null) next[k] = now;
    }
    if (differs) body.vitals = next;
  }
  return body;
}
