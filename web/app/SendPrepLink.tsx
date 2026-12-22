"use client";

import { useState } from "react";
import { api } from "@/lib/api";

/** Sends the patient a new link to get ready, and shows it so reception can also copy it. */
export default function SendPrepLink({ appointmentId }: { appointmentId: string }) {
  const [url, setUrl] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function send() {
    setBusy(true); setError(""); setNote("");
    try { setUrl((await api<{ url: string }>(`/appointments/${appointmentId}/prep-link`, { method: "POST" })).url); setNote("Link sent."); }
    catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  async function copy() {
    // Browsers only allow copying on https or localhost, so the link stays selectable too.
    try { await navigator.clipboard.writeText(url); setNote("Link copied."); }
    catch { setNote("Select the link and copy it."); }
  }
  return (
    <>
      <button type="button" className="small secondary" disabled={busy} onClick={send}>Send link</button>
      {url && <button type="button" className="small secondary" onClick={copy}>Copy link</button>}
      {note && <span className="ok" role="status">{note}</span>}
      {note.startsWith("Select") && <input readOnly aria-label="Link for the patient" value={url} onFocus={(e) => e.target.select()} />}
      {error && <span className="error" role="alert">{error}</span>}
    </>
  );
}
