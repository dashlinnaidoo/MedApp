import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, Switch, Text, View } from "react-native";
import { TIME_ZONE, api, time, type Appointment } from "../api";
import { Button, Field, Header, Pick, Section, c, s } from "../ui";

type Block = { weekday: number; start_time: string; end_time: string; slot_minutes: number };
type DayOff = { id: string; practitioner_id: string | null; first_day: string; last_day: string; reason: string | null };
type Calendar = { schedule: Block[]; works_public_holidays: boolean; days_off: DayOff[];
  holidays: { day: string; name: string }[]; to_move: Appointment[] };

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const VISIT_LENGTHS = ["10", "15", "20", "30", "45", "60"].map((v) => ({ value: v, label: `${v} min` }));

// Days are handled as plain "2026-12-25" text, so the phone's own time zone can't shift them.
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: TIME_ZONE });
const dayName = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString("en-ZA", {
  weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const range = (a: string, b: string) => (a === b ? dayName(a) : `${dayName(a)} to ${dayName(b)}`);

/** The doctor decides when they can be booked: days off, working days and public holidays. */
export default function MyCalendar({ token, staffId, onBack }: { token: string; staffId: string; onBack: () => void }) {
  const [cal, setCal] = useState<Calendar | null>(null);
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [reason, setReason] = useState("");
  const [hours, setHours] = useState<Block[] | null>(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const x = await api<Calendar>(`/staff/${staffId}/calendar`, {}, token);
      setCal({ ...x, schedule: x.schedule.map((b) => ({ ...b, start_time: b.start_time.slice(0, 5), end_time: b.end_time.slice(0, 5) })) });
    } catch (e) { setError((e as Error).message); }
  }, [staffId, token]);
  useEffect(() => { load(); }, [load]);

  async function run(done: string, path: string, method: string, body?: unknown) {
    if (busy) return false;
    setBusy(true); setError(""); setMsg("");
    try {
      await api(path, { method, ...(body === undefined ? {} : { body: JSON.stringify(body) }) }, token);
      setMsg(done);
      await load();
      return true;
    } catch (e) { setError((e as Error).message); return false; } finally { setBusy(false); }
  }

  // First tap picks the first day, a later second tap the last day, and a third starts again.
  function tapDay(d: string) {
    if (!first || last || d < first) { setFirst(d); setLast(""); } else if (d > first) setLast(d);
  }

  if (!cal) return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title="My calendar" />
      {error ? <Text style={s.error}>{error}</Text> : <ActivityIndicator color={c.primary} />}
      <Button title="Back" variant="quiet" onPress={onBack} />
    </ScrollView>
  );

  const Status = () => (<>
    {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
    {!!msg && <Text style={s.notice}>{msg}</Text>}
  </>);

  if (hours) return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title="Working days" subtitle="Patients can only book inside these hours." />
      {DAYS.map((d, weekday) => {
        const rows = hours.map((b, i) => ({ b, i })).filter(({ b }) => b.weekday === weekday);
        const change = (i: number, part: Partial<Block>) => setHours(hours.map((b, j) => (j === i ? { ...b, ...part } : b)));
        return (
          <Section key={d}>
            <View style={[s.row, { justifyContent: "space-between" }]}>
              <Text style={s.bold}>{d}</Text>
              <Switch accessibilityLabel={`Work on ${d}s`} value={rows.length > 0} trackColor={{ true: c.primary, false: c.line }}
                onValueChange={(on) => setHours(on
                  ? [...hours, { weekday, start_time: "08:00", end_time: "17:00", slot_minutes: hours[0]?.slot_minutes ?? 15 }]
                  : hours.filter((b) => b.weekday !== weekday))} />
            </View>
            {rows.length === 0 && <Text style={s.muted}>Not working</Text>}
            {rows.map(({ b, i }) => (
              <View key={i} style={{ gap: 8 }}>
                <TimeStep label="From" day={d} value={b.start_time} onChange={(v) => change(i, { start_time: v })} />
                <TimeStep label="Until" day={d} value={b.end_time} onChange={(v) => change(i, { end_time: v })} />
              </View>
            ))}
          </Section>
        );
      })}
      <Pick label="Length of each visit" options={VISIT_LENGTHS} value={String(hours[0]?.slot_minutes ?? 15)}
        onChange={(v) => v && setHours(hours.map((b) => ({ ...b, slot_minutes: Number(v) })))} />
      <Text style={s.small}>To set a lunch break or different visit lengths per day, use My calendar on the practice website.</Text>
      <Status />
      <Button title="Save working days" disabled={busy} onPress={async () => {
        if (await run("Working days saved.", `/staff/${staffId}/schedule`, "PUT", hours)) setHours(null); }} />
      <Button title="Cancel" variant="quiet" onPress={() => { setHours(null); setError(""); }} />
    </ScrollView>
  );

  const worksOn = DAYS.map((d, i) => ({ d, blocks: cal.schedule.filter((b) => b.weekday === i) })).filter((x) => x.blocks.length);
  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title="My calendar" subtitle="Choose when patients can book you." />
      <Status />

      {cal.to_move.length > 0 && (
        <Section title="Patients to move" tone="alert">
          <Text style={s.body}>These patients are still booked at a time you are now off. Reception sees this list too and can move them.</Text>
          {cal.to_move.map((a) => (
            <Text key={a.id} style={s.bold}>{a.patient_name}, {new Date(a.starts_at).toLocaleDateString("en-ZA", {
              weekday: "short", day: "numeric", month: "short", timeZone: TIME_ZONE })} at {time(a.starts_at)}</Text>
          ))}
        </Section>
      )}

      <Section title="Add days off">
        <Text style={s.muted}>{!first ? "Tap the first day you are off." : !last ? "Tap the last day too, or add just this day." : "Tap a day to start again."}</Text>
        <Month first={first} last={last} onTap={tapDay} />
        {!!first && (<>
          <Text style={s.bold}>{range(first, last || first)}</Text>
          <Field label="Reason (optional, staff only)" value={reason} onChangeText={setReason} maxLength={100} />
          <Button title={last ? "Add these days off" : "Add this day off"} disabled={busy} onPress={async () => {
            if (await run("Added. Nobody can book you on those days.", "/days-off", "POST",
              { practitioner_id: staffId, first_day: first, last_day: last || first, reason: reason.trim() || null })) {
              setFirst(""); setLast(""); setReason("");
            } }} />
        </>)}
      </Section>

      <Text style={s.h2}>Days off planned</Text>
      {cal.days_off.length === 0 && <Text style={s.muted}>None planned.</Text>}
      {cal.days_off.map((o) => (
        <View key={o.id} style={s.listItem}>
          <Text style={s.bold}>{range(o.first_day, o.last_day)}</Text>
          {(!!o.reason || !o.practitioner_id) && (
            <Text style={s.muted}>{o.practitioner_id ? o.reason : `Practice closed${o.reason ? `: ${o.reason}` : ""}`}</Text>)}
          {!!o.practitioner_id && <Button title="Remove" variant="quiet" disabled={busy}
            onPress={() => run("Removed. Those days can be booked again.", `/days-off/${o.id}`, "DELETE")} />}
        </View>
      ))}

      <Text style={s.h2}>Working days</Text>
      <Section>
        {worksOn.length === 0 && <Text style={s.muted}>No working days set, so nobody can book you.</Text>}
        {worksOn.map(({ d, blocks }) => (
          <Text key={d} style={s.body}><Text style={s.bold}>{d}</Text>  {blocks.map((b) => `${b.start_time} to ${b.end_time}`).join(", ")}</Text>
        ))}
        <Button title="Change working days" variant="secondary" onPress={() => { setMsg(""); setError(""); setHours(cal.schedule); }} />
      </Section>

      <Text style={s.h2}>Public holidays</Text>
      <Section>
        <View style={[s.row, { justifyContent: "space-between" }]}>
          <Text style={[s.bold, { flexShrink: 1 }]}>I work on public holidays</Text>
          <Switch accessibilityLabel="I work on public holidays" value={cal.works_public_holidays} disabled={busy}
            trackColor={{ true: c.primary, false: c.line }}
            onValueChange={async (on) => { await run(on ? "Public holidays are open for booking." : "Public holidays are closed for booking.",
              `/staff/${staffId}/public-holidays`, "PUT", { works_public_holidays: on }); }} />
        </View>
        <Text style={s.muted}>{cal.works_public_holidays ? "Holidays on your working days can be booked." : "Nobody can book you on these days."}</Text>
        {cal.holidays.map((h) => <Text key={h.day} style={s.body}>{dayName(h.day)}: {h.name}</Text>)}
      </Section>
      <Button title="Back" variant="quiet" onPress={onBack} />
    </ScrollView>
  );
}

/** Later and earlier buttons in half-hour steps: easier for thumbs than typing a time. */
function TimeStep({ label, day, value, onChange }: { label: string; day: string; value: string; onChange: (v: string) => void }) {
  const mins = Number(value.slice(0, 2)) * 60 + Number(value.slice(3, 5));
  const move = (by: number) => {
    const m = Math.min(23 * 60 + 30, Math.max(0, mins + by));
    onChange(`${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`);
  };
  return (
    <View style={[s.row, { justifyContent: "space-between" }]}>
      <Text style={[s.body, { width: 60 }]}>{label}</Text>
      <Pressable accessibilityRole="button" accessibilityLabel={`${day} ${label.toLowerCase()} earlier`} onPress={() => move(-30)} style={s.chip}>
        <Text style={s.bold}>−</Text></Pressable>
      <Text style={[s.big, { width: 76, textAlign: "center" }]}>{value}</Text>
      <Pressable accessibilityRole="button" accessibilityLabel={`${day} ${label.toLowerCase()} later`} onPress={() => move(30)} style={s.chip}>
        <Text style={s.bold}>+</Text></Pressable>
    </View>
  );
}

/** One month at a time; days that are past can't be tapped. */
function Month({ first, last, onTap }: { first: string; last: string; onTap: (d: string) => void }) {
  const now = today();
  const [shown, setShown] = useState(now.slice(0, 7));
  const [y, m] = shown.split("-").map(Number);
  const step = (n: number) => setShown(new Date(Date.UTC(y, m - 1 + n, 1)).toISOString().slice(0, 7));
  const blanks = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7;
  const cells = [...Array<string>(blanks).fill(""),
    ...Array.from({ length: new Date(Date.UTC(y, m, 0)).getUTCDate() }, (_, i) => `${shown}-${String(i + 1).padStart(2, "0")}`)];
  while (cells.length % 7) cells.push("");
  return (
    <View style={{ gap: 4 }}>
      <View style={[s.row, { justifyContent: "space-between" }]}>
        <Pressable accessibilityRole="button" accessibilityLabel="Previous month" disabled={shown <= now.slice(0, 7)}
          onPress={() => step(-1)} style={[s.chip, shown <= now.slice(0, 7) && { opacity: 0.3 }]}><Text style={s.bold}>‹</Text></Pressable>
        <Text style={s.bold}>{new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-ZA", { month: "long", year: "numeric", timeZone: "UTC" })}</Text>
        <Pressable accessibilityRole="button" accessibilityLabel="Next month" onPress={() => step(1)} style={s.chip}><Text style={s.bold}>›</Text></Pressable>
      </View>
      <View style={{ flexDirection: "row" }}>
        {["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((d) => <Text key={d} style={[s.small, { flex: 1, textAlign: "center" }]}>{d}</Text>)}
      </View>
      {Array.from({ length: cells.length / 7 }, (_, w) => (
        <View key={w} style={{ flexDirection: "row" }}>
          {cells.slice(w * 7, w * 7 + 7).map((d, i) => {
            const on = !!d && !!first && d >= first && d <= (last || first);
            const past = d < now;
            return (
              <Pressable key={d || i} disabled={!d || past} onPress={() => onTap(d)} accessibilityRole={d ? "button" : undefined}
                accessibilityLabel={d ? dayName(d) : undefined} accessibilityState={{ selected: on, disabled: !d || past }}
                style={{ flex: 1, minHeight: 46, alignItems: "center", justifyContent: "center", borderRadius: 8,
                  backgroundColor: on ? c.primary : "transparent" }}>
                <Text style={[s.body, on && { color: "#fff" }, !!d && past && { color: c.line }]}>{d ? Number(d.slice(8)) : ""}</Text>
              </Pressable>
            );
          })}
        </View>
      ))}
    </View>
  );
}
