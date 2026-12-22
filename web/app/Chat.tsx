"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { TIME_ZONE, formatDate, formatTime } from "@/lib/api";
import { MAX_MESSAGE, type ChatMessage } from "@/lib/messages";

/** The messages of one conversation, for the practice and for patients. ``mine`` is the reader's own side. */
export function ChatLog({ messages, mine, button }: {
  messages: ChatMessage[]; mine: "patient" | "staff"; button?: (m: ChatMessage) => ReactNode;
}) {
  const log = useRef<HTMLDivElement>(null);
  const last = messages[messages.length - 1]?.id;
  // Show the newest message, without moving the rest of the page.
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight }); }, [last]);
  let day = "";
  return (
    <div className="chat-log" ref={log} role="log" aria-label="Messages" tabIndex={0}>
      {messages.map((m) => {
        const thisDay = new Date(m.created_at).toLocaleDateString("en-CA", { timeZone: TIME_ZONE });
        const newDay = thisDay !== day;
        day = thisDay;
        const emergency = m.action === "emergency";
        return (
          <div key={m.id} style={{ display: "contents" }}>
            {newDay && <p className="chat-day">{formatDate(m.created_at)}</p>}
            <div className={`bubble ${m.sender === mine ? "mine" : "theirs"}${m.sender === "assistant" ? " auto" : ""}${emergency ? " emergency" : ""}`}>
              <p className="from">{m.sender === mine && mine === "patient" ? "You" : m.sender_name} · {formatTime(m.created_at)}</p>
              <p className="text">{emergency ? <WithPhones text={m.body} /> : m.body}</p>
              {button?.(m)}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Makes 112, 10177 and South African phone numbers tappable. */
function WithPhones({ text }: { text: string }) {
  return <>{text.split(/(\b112\b|\b10177\b|\b0800 ?\d{3} ?\d{3}\b|(?:\+27 ?|\b0)\d{2} ?\d{3} ?\d{4}\b)/).map((part, i) => (
    i % 2 ? <a key={i} href={`tel:${part.replaceAll(" ", "")}`}>{part}</a> : part))}</>;
}

/** The box to type in. Enter adds a line, Ctrl+Enter sends. What was typed stays when sending fails. */
export function Composer({ id, label, value, onChange, onSend, busy, error }: {
  id: string; label: string; value: string; onChange: (v: string) => void; onSend: () => void; busy: boolean; error: string;
}) {
  const left = MAX_MESSAGE - value.trim().length;
  return (
    <form className="composer" onSubmit={(e) => { e.preventDefault(); onSend(); }}>
      <label htmlFor={id}>{label}</label>
      <textarea id={id} rows={3} value={value} onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); if (!busy && value.trim() && left >= 0) onSend(); } }} />
      {left < 200 && <p className={left < 0 ? "error" : "muted"} style={{ margin: "0.25rem 0 0" }}>
        {left < 0 ? `${-left} characters too long` : `${left} characters left`}</p>}
      {error && <p className="error" role="alert" style={{ margin: "0.4rem 0 0" }}>{error}</p>}
      <p className="buttons" style={{ margin: "0.6rem 0 0" }}>
        <button type="submit" disabled={busy || !value.trim() || left < 0}>{busy ? "Sending…" : "Send"}</button>
      </p>
    </form>
  );
}
