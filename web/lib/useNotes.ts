/**
 * Notes that save themselves three seconds after typing stops. The phone app keeps the same
 * file in mobile/src/useNotes.ts.
 *
 * Text that isn't saved yet lives in memory only, never in the browser's storage, and is
 * never thrown away without telling: not by an older screen, an expired sign-in or a signature.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { badVitals, boxOf, changes, merge, same, type Clash, type Limits, type Notes } from "./notes";

export const SAVE_AFTER = 3_000;
const TRY_AGAIN_AFTER = 10_000;

export type SaveState =
  | { kind: "ready" } | { kind: "saving" } | { kind: "saved"; at: Date }
  /** No connection (it is tried again), or the server refused the text. */
  | { kind: "failed"; message: string; retry: boolean }
  | { kind: "signed-out" };
/** "merged": saved, but another screen's changes came in with it. "stopped": not saved; the screen says why. */
export type SaveResult = "saved" | "merged" | "stopped";
type Call = <R>(path: string, init?: { method?: string; body?: string }) => Promise<R>;

export function useNotes<T extends Notes>({ call, fields, limits }: { call: Call; fields: readonly string[]; limits: Limits }) {
  const [saved, setSaved] = useState<T | null>(null);
  const [draft, setDraft] = useState<T | null>(null);
  const [state, setState] = useState<SaveState>({ kind: "ready" });
  const [clashes, setClashes] = useState<Clash[]>([]);
  /** Boxes that another screen changed and that are now on this one too. */
  const [news, setNews] = useState<string[]>([]);
  /** Typed here, but the visit was signed on another screen before it could be saved. */
  const [left, setLeft] = useState<Clash[]>([]);

  // The newest values, for work that finishes after the screen has been drawn again.
  const now = useRef({ saved, draft, clashes, call, fields, limits });
  now.current.call = call; now.current.fields = fields; now.current.limits = limits;
  const busy = useRef<Promise<SaveResult> | null>(null);
  const refused = useRef<T | null>(null);

  const put = useCallback((s: T, d: T, c: Clash[] = now.current.clashes) => {
    Object.assign(now.current, { saved: s, draft: d, clashes: c });
    setSaved(s); setDraft(d); setClashes(c);
  }, []);
  /** Show this record as it is on the server, e.g. when it is opened or signed. */
  const show = useCallback((x: T) => put(x, x, []), [put]);

  const set = useCallback(<K extends keyof T>(k: K, v: T[K] | ((was: T[K]) => T[K])) => {
    const d = now.current.draft;
    if (!d) return;
    const value = typeof v === "function" ? (v as (was: T[K]) => T[K])(d[k]) : v;
    now.current.draft = { ...d, [k]: value };
    setDraft(now.current.draft);
  }, []);

  const pending = (s = now.current.saved, d = now.current.draft) =>
    (s && d ? changes(s, d, now.current.fields, now.current.limits) : {});

  /** Bring in what another screen saved. */
  const takeIn = useCallback((theirs: T): SaveResult => {
    const { saved: base, draft: mine, fields: f, limits: l } = now.current;
    if (!base || !mine) return "stopped";
    if (theirs.version === base.version && theirs.status === base.status) return "saved";
    const typed = Object.keys(changes(base, mine, f, l));
    if (theirs.status === "signed" && base.status !== "signed") {
      setLeft((was) => [...was, ...typed.map((k) => ({ field: k, mine: boxOf(mine, k), theirs: boxOf(theirs, k) }))]);
      show(theirs);
      return "stopped";
    }
    const { merged, clashes: found } = merge(base, mine, theirs, f);
    // A clash nobody settled yet keeps waiting, also when something else changed this time.
    for (const old of now.current.clashes) {
      if (!found.some((x) => x.field === old.field) && !same(boxOf(mine, old.field), boxOf(theirs, old.field)))
        found.push({ field: old.field, mine: boxOf(mine, old.field), theirs: boxOf(theirs, old.field) });
    }
    const changed = Object.keys(changes(base, theirs, f, l)).filter((k) => !found.some((x) => x.field === k));
    setNews((was) => [...new Set([...was, ...changed])]);
    put(theirs, merged, found);
    return found.length ? "stopped" : "merged";
  }, [put, show]);

  const send = useCallback(async (autosave: boolean, extra: Record<string, unknown>): Promise<SaveResult> => {
    let result: SaveResult = "saved";
    for (let turn = 0; turn < 4; turn++) {
      const { saved: base, draft: mine } = now.current;
      if (!base || !mine || now.current.clashes.length) return "stopped";
      const body = pending();
      if (!Object.keys(body).length) return result;
      setState({ kind: "saving" });
      try {
        const x = await now.current.call<T>(`/consultations/${base.id}`, {
          method: "PATCH", body: JSON.stringify({ ...body, ...extra, base_version: base.version, autosave }) });
        // More may have been typed while this was on its way: that stays, and is saved next.
        const next = merge(mine, now.current.draft!, x, now.current.fields).merged;
        for (const k of badVitals(mine.vitals, now.current.limits)) next.vitals[k] = now.current.draft!.vitals[k] ?? null; // half typed
        put(x, next, []);
        setState({ kind: "saved", at: new Date() });
        return result;
      } catch (e) {
        const { status, message } = e as Error & { status?: number };
        if (status === 409) {
          try {
            const came = takeIn(await now.current.call<T>(`/consultations/${base.id}`));
            setState({ kind: "ready" });
            if (came === "stopped") return came;
            if (came === "saved") { setState({ kind: "failed", message, retry: false }); refused.current = now.current.draft; return "stopped"; }
            result = "merged";
            continue;
          } catch (again) { return fail(again as Error & { status?: number }); }
        }
        return fail(e as Error & { status?: number });
      }
    }
    setState({ kind: "failed", message: "Another screen is changing these notes at the same time.", retry: true });
    return "stopped";

    function fail(e: Error & { status?: number }): SaveResult {
      if (e.status === 401) setState({ kind: "signed-out" });
      else {
        const retry = !e.status || e.status >= 500;
        refused.current = retry ? null : now.current.draft;
        setState({ kind: "failed", retry, message: retry ? "MediFlow can't be reached. Check the internet connection." : e.message });
      }
      return "stopped";
    }
  }, [put, takeIn]);

  /** Save now. One save at a time, so they arrive in the order they were typed. */
  const save = useCallback(async (extra: Record<string, unknown> = {}, autosave = false): Promise<SaveResult> => {
    while (busy.current) await busy.current;
    const job = send(autosave, extra);
    busy.current = job;
    try { return await job; } finally { busy.current = null; }
  }, [send]);

  /** Look whether another screen changed something, e.g. the nurse finished the vitals. */
  const refresh = useCallback(async () => {
    const id = now.current.saved?.id;
    if (!id || busy.current) return;
    try {
      const x = await now.current.call<T>(`/consultations/${id}`);
      if (!busy.current && x.version >= (now.current.saved?.version ?? 0)) takeIn(x);
    } catch { /* the next save says what is wrong */ }
  }, [takeIn]);

  /** Settle one clash: keep what was typed here, what the other screen saved, or both. */
  const choose = useCallback((clash: Clash, value: unknown) => {
    const { saved: s, draft: d, clashes: c } = now.current;
    if (!s || !d) return;
    const vital = clash.field.startsWith("vitals.") ? clash.field.slice(7) : null;
    const next = vital ? { ...d, vitals: { ...d.vitals, [vital]: value as number | null } } : { ...d, [clash.field]: value };
    put(s, next as T, c.filter((x) => x.field !== clash.field));
  }, [put]);

  const unsaved = !!saved && !!draft && (Object.keys(pending(saved, draft)).length > 0
    || badVitals(draft.vitals, limits).length > 0);
  const waiting = unsaved && saved?.status !== "signed" && !clashes.length && state.kind !== "signed-out"
    && !(state.kind === "failed" && !state.retry && refused.current === draft);
  useEffect(() => {
    if (!waiting) return;
    const t = setTimeout(() => save({}, true), state.kind === "failed" ? TRY_AGAIN_AFTER : SAVE_AFTER);
    return () => clearTimeout(t);
  }, [waiting, draft, state, save]);

  // Leaving the screen inside the app: send what is left. Closing the page is up to each screen.
  useEffect(() => () => {
    if (now.current.saved?.status === "draft" && !now.current.clashes.length && Object.keys(pending()).length) save({}, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return {
    saved, draft, state, clashes, news, left, set, show, save, refresh, choose,
    unsaved: unsaved || left.length > 0,
    /** Everything is saved, except a vital sign that is half typed or can't be right. */
    checkVitals: unsaved && !Object.keys(pending(saved, draft)).length,
    latest: () => now.current.saved,
    /** After signing in again. */
    resume: () => { setState({ kind: "ready" }); return save({}, true); },
    dismissNews: () => setNews([]), dismissLeft: () => setLeft([]),
  };
}
