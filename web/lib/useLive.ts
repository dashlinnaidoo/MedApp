"use client";

import { useEffect, useRef } from "react";
import { API_URL, getToken } from "./api";

/*
 * Live updates from the practice (/ws/queue). Everything on the page shares one
 * connection. It reconnects by itself when the Wi-Fi drops or the API restarts.
 */
export type LiveEvent = { type: string; id?: string; status?: string };
type Listener = (e: LiveEvent) => void;

const listeners = new Set<Listener>();
let socket: WebSocket | null = null;
let ping: ReturnType<typeof setInterval> | undefined;
let retry: ReturnType<typeof setTimeout> | undefined;

function connect() {
  const token = getToken();
  if (socket || !token || listeners.size === 0) return;
  const ws = new WebSocket(`${API_URL.replace(/^http/, "ws")}/ws/queue?token=${token}`);
  socket = ws;
  ws.onmessage = (m) => {
    let event: LiveEvent;
    try { event = JSON.parse(m.data); } catch { return; }
    listeners.forEach((l) => l(event));
  };
  ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25_000);
  ws.onclose = () => {
    if (socket !== ws) return;
    socket = null;
    clearInterval(ping);
    clearTimeout(retry);
    retry = setTimeout(connect, 5_000);
  };
}

function disconnect() {
  const ws = socket;
  socket = null;
  clearInterval(ping);
  clearTimeout(retry);
  ws?.close();
}

/** Calls back on every live event, e.g. "queue.changed" or "tasks.changed", while the screen is open. */
export function useLive(onEvent: Listener, enabled = true) {
  const latest = useRef(onEvent);
  useEffect(() => { latest.current = onEvent; });
  useEffect(() => {
    if (!enabled) return;
    const listener: Listener = (e) => latest.current(e);
    listeners.add(listener);
    connect();
    return () => {
      listeners.delete(listener);
      if (listeners.size === 0) disconnect();
    };
  }, [enabled]);
}
