"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

const KINDS = [
  ["follow_up_invites", "Follow-up is due", "Two weeks before the doctor wants to see them again, if nothing is booked."],
  ["missed_visit_messages", "Missed visit", "Two hours after a visit they didn't arrive for, with a link to choose another time."],
  ["account_reminders", "Account reminder", "When they have owed something for 30, 60 and 90 days. Never while their medical aid is still busy, and never with the amount."],
] as const;
type Switches = Record<(typeof KINDS)[number][0], boolean>;

/** Messages the practice sends by itself, which the manager can turn off. */
export default function AutomaticMessages() {
  const [on, setOn] = useState<Switches | null>(null);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<Switches>("/practice/messages").then(setOn).catch((e) => setError(e.message)); }, []);
  async function change(k: keyof Switches, title: string) {
    setBusy(true); setError(""); setSaved("");
    try {
      const now = await api<Switches>("/practice/messages", { method: "PUT", body: JSON.stringify({ ...on, [k]: !on![k] }) });
      setOn(now); setSaved(`Saved. “${title}” is turned ${now[k] ? "on" : "off"}.`);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  if (!on) return error ? <p className="alert" role="alert">{error}</p> : null;
  return (
    <section className="card">
      <h2>Messages that go out by themselves</h2>
      <p className="muted">Patients get each message once, between 08:00 and 18:00.</p>
      <fieldset className="price-list">
        <legend>Send patients a message for</legend>
        {KINDS.map(([k, title, about]) => (
          <label key={k}><input type="checkbox" checked={on[k]} disabled={busy} onChange={() => change(k, title)} />
            <strong>{title}</strong>. <span className="muted">{about}</span></label>
        ))}
      </fieldset>
      {error && <p className="error" role="alert">{error}</p>}
      {saved && <p className="ok" role="status">{saved}</p>}
    </section>
  );
}
