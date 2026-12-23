"use client";

import { useState } from "react";
import { api } from "@/lib/api";

/** For a colleague who lost their phone. Asks once more, since it makes their account easier to get into. */
export default function ResetTwoStep({ person, onDone, onError }: {
  person: { id: string; full_name: string }; onDone: (message: string) => void; onError: (message: string) => void;
}) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);

  async function reset() {
    setBusy(true); onError("");
    try {
      await api(`/staff/${person.id}/mfa/reset`, { method: "POST" });
      onDone(`Two-step sign-in is reset for ${person.full_name}. They can sign in with their password and set it up again.`);
      setAsking(false);
    } catch (err) { onError((err as Error).message); }
    finally {
      setBusy(false);
      window.scrollTo({ top: 0, behavior: "smooth" });  // the message is at the top
    }
  }

  if (!asking) return <button className="small secondary" onClick={() => setAsking(true)}>Reset two-step sign-in</button>;
  return (
    <span role="group" aria-label={`Reset two-step sign-in for ${person.full_name}`}>
      <small>Only do this if you are sure {person.full_name} asked for it.</small><br />
      <button className="small danger" disabled={busy} onClick={reset}>Yes, reset</button>{" "}
      <button className="small secondary" disabled={busy} onClick={() => setAsking(false)}>Cancel</button>
    </span>
  );
}
