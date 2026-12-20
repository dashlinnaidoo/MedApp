"use client";

import { useState } from "react";
import { API_URL, PRACTICE_ID, formatTime } from "@/lib/api";

type Result = { first_name: string; appointment_time: string; queue_position: number; estimated_wait_minutes: number };

/** Waiting-room tablet. No phone or account needed: patients type the code
 *  from their SMS or appointment card, or their ID number and birth date. */
export default function Kiosk() {
  const [mode, setMode] = useState<"ref" | "id">("ref");
  const [reference, setReference] = useState("");
  const [idNumber, setIdNumber] = useState("");
  // Passport and permit numbers have letters, so only SA IDs get the number keypad.
  const [idType, setIdType] = useState("sa_id");
  const [dob, setDob] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    const body = mode === "ref"
      ? { practice_id: PRACTICE_ID, reference }
      : { practice_id: PRACTICE_ID, id_number: idNumber, date_of_birth: dob };
    const res = await fetch(`${API_URL}/checkin`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) { setError(typeof data.detail === "string" ? data.detail : "Please see reception."); return; }
    setResult(data);
    setTimeout(() => { setResult(null); setReference(""); setIdNumber(""); setDob(""); }, 10_000);
  }

  if (result) {
    return (
      <main className="kiosk card" aria-live="polite">
        <h1>Thank you, {result.first_name}</h1>
        <p>You&apos;re checked in for {formatTime(result.appointment_time)}.</p>
        <p>You are number <strong>{result.queue_position}</strong> in the queue.
          Estimated wait: about <strong>{result.estimated_wait_minutes} minutes</strong>.</p>
        <p className="muted">Please take a seat.</p>
      </main>
    );
  }

  return (
    <main className="kiosk card">
      <h1>Welcome. Please check in.</h1>
      <p>
        <button type="button" className={mode === "ref" ? "" : "secondary"} onClick={() => setMode("ref")}>
          I have a booking code
        </button>
        <button type="button" className={mode === "id" ? "" : "secondary"} onClick={() => setMode("id")}>
          Use my ID number
        </button>
      </p>
      <form onSubmit={submit}>
        {mode === "ref" ? (
          <>
            <label htmlFor="ref">Booking code (on your SMS or appointment card)</label>
            <input id="ref" autoCapitalize="characters" maxLength={6} value={reference}
              onChange={(e) => setReference(e.target.value.toUpperCase())} required />
          </>
        ) : (
          <>
            <label htmlFor="idtype">I have a</label>
            <select id="idtype" value={idType} onChange={(e) => setIdType(e.target.value)}>
              <option value="sa_id">South African ID</option>
              <option value="passport">Passport</option>
              <option value="permit">Asylum or refugee permit</option>
            </select>
            <label htmlFor="idn">{idType === "sa_id" ? "ID number" : "Document number"}</label>
            <input id="idn" inputMode={idType === "sa_id" ? "numeric" : "text"} autoCapitalize="characters"
              value={idNumber} onChange={(e) => setIdNumber(e.target.value)} required />
            <label htmlFor="dob">Date of birth</label>
            <input id="dob" type="date" value={dob} onChange={(e) => setDob(e.target.value)} required />
          </>
        )}
        {error && <p className="error">{error}</p>}
        <button type="submit">Check in</button>
      </form>
      <p className="muted">No booking? Please go to reception.</p>
    </main>
  );
}
