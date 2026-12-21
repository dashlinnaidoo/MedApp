"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { TIME_ZONE, api, formatDay, formatWhen, type Appointment, type DayOff } from "@/lib/api";

type Block = { weekday: number; start_time: string; end_time: string; slot_minutes: number };
type Calendar = { schedule: Block[]; works_public_holidays: boolean; days_off: DayOff[];
  holidays: { day: string; name: string }[]; to_move: Appointment[] };

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: TIME_ZONE });

/** Everything that decides when a doctor can be booked: working days, days off and public holidays. */
export default function WorkCalendar({ staffId, name }: { staffId: string; name?: string }) {
  const [cal, setCal] = useState<Calendar | null>(null);
  const [blocks, setBlocks] = useState<Block[]>([]);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const who = name ?? "You";

  const load = useCallback(async (keepHours = false) => {
    try {
      const c = await api<Calendar>(`/staff/${staffId}/calendar`);
      setCal(c);
      // Adding a day off mustn't throw away hours that are being changed.
      if (!keepHours) setBlocks(c.schedule.map((b) => ({ ...b, start_time: b.start_time.slice(0, 5), end_time: b.end_time.slice(0, 5) })));
    } catch (e) { setError((e as Error).message); }
  }, [staffId]);
  useEffect(() => { load(); }, [load]);

  async function run(done: string, work: () => Promise<unknown>, keepHours = true) {
    setError(""); setMsg("");
    try { await work(); setMsg(done); await load(keepHours); return true; }
    catch (e) { setError((e as Error).message); return false; }
    finally { window.scrollTo({ top: 0, behavior: "smooth" }); }  // the message is at the top
  }

  const change = (i: number, part: Partial<Block>) => setBlocks(blocks.map((b, j) => (j === i ? { ...b, ...part } : b)));
  const addHours = (weekday: number) => {
    const last = blocks.filter((b) => b.weekday === weekday).at(-1);
    setBlocks([...blocks, last ? { ...last, start_time: last.end_time, end_time: "" }
      : { weekday, start_time: "08:00", end_time: "17:00", slot_minutes: blocks[0]?.slot_minutes ?? 15 }]);
  };

  if (!cal) return error ? <p className="alert" role="alert">{error}</p> : <p className="muted">Loading…</p>;
  return (
    <>
      {error && <p className="alert" role="alert">{error}</p>}
      {msg && <p className="ok" role="status">{msg}</p>}

      {cal.to_move.length > 0 && (
        <section className="card">
          <h2>Patients still booked at closed times</h2>
          <p className="muted">These bookings were made before the time was closed. Move each one, or cancel it on the day sheet.
            Reception sees this list too.</p>
          <MoveList rows={cal.to_move} />
        </section>
      )}

      <DaysOff title="Days off" rows={cal.days_off} practitionerId={staffId}
        help={`Nobody can book ${name ?? "you"} on these days. Patients only see that the doctor is away, not the reason.`}
        run={run} />

      <section className="card">
        <h2>Working days</h2>
        <p className="muted">Patients and reception can only book inside these hours. For a lunch break, add a second set of hours.</p>
        {DAYS.map((d, weekday) => {
          const rows = blocks.map((b, i) => ({ b, i })).filter(({ b }) => b.weekday === weekday);
          return (
            <div key={d} className="work-day">
              <label><input type="checkbox" checked={rows.length > 0}
                onChange={() => (rows.length ? setBlocks(blocks.filter((b) => b.weekday !== weekday)) : addHours(weekday))} /> {d}</label>
              <div>
                {rows.length === 0 && <span className="muted">Not working</span>}
                {rows.map(({ b, i }) => (
                  <div className="hours" key={i}>
                    <input type="time" aria-label={`${d} from`} value={b.start_time} onChange={(e) => change(i, { start_time: e.target.value })} />
                    <span>to</span>
                    <input type="time" aria-label={`${d} until`} value={b.end_time} onChange={(e) => change(i, { end_time: e.target.value })} />
                    <select aria-label={`${d} visit length`} value={b.slot_minutes} onChange={(e) => change(i, { slot_minutes: Number(e.target.value) })}>
                      {[...new Set([10, 15, 20, 30, 45, 60, b.slot_minutes])].sort((x, y) => x - y).map((m) => <option key={m} value={m}>{m} min visits</option>)}
                    </select>
                    {rows.length > 1 && <button className="small secondary" onClick={() => setBlocks(blocks.filter((_, j) => j !== i))}>Remove</button>}
                  </div>
                ))}
                {rows.length > 0 && <a href="#" onClick={(e) => { e.preventDefault(); addHours(weekday); }}>Add more hours</a>}
              </div>
            </div>
          );
        })}
        <p><button onClick={() => {
          if (blocks.some((b) => !b.start_time || !b.end_time)) { setMsg(""); setError("Fill in the start and end time of every set of hours."); window.scrollTo({ top: 0, behavior: "smooth" }); return; }
          run("Working days saved.", () => api(`/staff/${staffId}/schedule`, { method: "PUT", body: JSON.stringify(blocks) }), false);
        }}>Save working days</button></p>
      </section>

      <section className="card">
        <h2>Public holidays</h2>
        <label style={{ fontWeight: 400 }}><input type="checkbox" style={{ width: "auto", marginRight: 8 }} checked={cal.works_public_holidays}
          onChange={(e) => { const works = e.target.checked;
            run(works ? "Public holidays are open for booking." : "Public holidays are closed for booking.", () =>
              api(`/staff/${staffId}/public-holidays`, { method: "PUT", body: JSON.stringify({ works_public_holidays: works }) })); }} />
          {who} work{name ? "s" : ""} on public holidays</label>
        <p className="muted">{cal.works_public_holidays
          ? "Holidays that fall on a working day can be booked. To take one off, add it as a day off."
          : "Nobody can book on these days."}</p>
        <table><tbody>
          {cal.holidays.map((h) => <tr key={h.day}><td>{formatDay(h.day)}</td><td>{h.name}</td></tr>)}
        </tbody></table>
      </section>
    </>
  );
}

type Run = (done: string, work: () => Promise<unknown>) => Promise<boolean>;

/** Days off for one doctor, or, without a doctor, days the whole practice is closed. */
export function DaysOff({ title, help, rows, practitionerId, run }: {
  title: string; help: string; rows: DayOff[]; practitionerId?: string; run: Run }) {
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [reason, setReason] = useState("");
  async function add(e: React.FormEvent) {
    e.preventDefault();
    const ok = await run("Added. Those days are closed for booking.", () => api("/days-off", { method: "POST", body: JSON.stringify({
      practitioner_id: practitionerId ?? null, first_day: first, last_day: last || first, reason: reason.trim() || null }) }));
    if (ok) { setFirst(""); setLast(""); setReason(""); }
  }
  return (
    <section className="card">
      <h2>{title}</h2>
      <p className="muted">{help}</p>
      <form onSubmit={add}>
        <div className="row">
          <div><label htmlFor="off-first">First day</label>
            <input id="off-first" type="date" required min={today()} value={first} onChange={(e) => setFirst(e.target.value)} /></div>
          <div><label htmlFor="off-last">Last day <span className="muted" style={{ fontWeight: 400 }}>(empty for one day)</span></label>
            <input id="off-last" type="date" min={first || today()} value={last} onChange={(e) => setLast(e.target.value)} /></div>
          <div><label htmlFor="off-why">Reason <span className="muted" style={{ fontWeight: 400 }}>(staff only, optional)</span></label>
            <input id="off-why" maxLength={100} value={reason} onChange={(e) => setReason(e.target.value)} /></div>
        </div>
        <p><button type="submit">{practitionerId ? "Add days off" : "Close these days"}</button></p>
      </form>
      {rows.length === 0 ? <p className="muted">None planned.</p> : (
        <table><tbody>
          {rows.map((o) => (
            <tr key={o.id}>
              <td>{formatDay(o.first_day)}{o.last_day !== o.first_day && ` to ${formatDay(o.last_day)}`}</td>
              <td className="muted">{practitionerId && !o.practitioner_id ? "Practice closed" : ""}{practitionerId && !o.practitioner_id && o.reason ? ": " : ""}{o.reason}</td>
              <td style={{ textAlign: "right" }}>{(!practitionerId || o.practitioner_id) && (
                <button className="small secondary" onClick={() => run("Removed. Those days can be booked again.", () =>
                  api(`/days-off/${o.id}`, { method: "DELETE" }))}>Remove</button>)}</td>
            </tr>
          ))}
        </tbody></table>
      )}
    </section>
  );
}

export const moveLink = (a: Appointment) =>
  `/book?patient=${a.patient_id}&reschedule=${a.id}&type=${encodeURIComponent(a.consultation_type)}${a.practitioner_id ? `&doctor=${a.practitioner_id}` : ""}`;

/** Bookings on days that have since been closed, each with a link to move it. */
export function MoveList({ rows }: { rows: Appointment[] }) {
  return (
    <div className="table-wrap"><table><tbody>
      {rows.map((a) => (
        <tr key={a.id}>
          <td>{formatWhen(a.starts_at)}</td>
          <td><Link href={`/patients/${a.patient_id}`}>{a.patient_name}</Link></td>
          <td>{a.practitioner_name}</td>
          <td style={{ textAlign: "right" }}><Link href={moveLink(a)}><button className="small">Move</button></Link></td>
        </tr>
      ))}
    </tbody></table></div>
  );
}
