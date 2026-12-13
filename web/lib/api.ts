export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export const PRACTICE_ID = process.env.NEXT_PUBLIC_PRACTICE_ID ?? "";

export type Appointment = {
  id: string;
  patient_id: string;
  starts_at: string;
  duration_minutes: number;
  consultation_type: string;
  status: string;
  source: string;
  reference: string;
  checked_in_at: string | null;
};

export type QueueEntry = {
  appointment: Appointment;
  patient_name: string;
  estimated_wait_minutes: number | null;
};

const TOKEN_KEY = "mediflow.staffToken";

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  // sessionStorage clears when the browser tab closes, which suits shared
  // reception computers. Tokens also expire after 30 minutes on the server.
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null) {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

export async function api<T>(path: string, init: RequestInit = {}, token = getToken()): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init.headers,
    },
  });
  if (res.status === 401 && typeof window !== "undefined" && token === getToken()) {
    setToken(null);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export function formatTime(iso: string) {
  return new Date(iso).toLocaleTimeString("en-ZA", { hour: "2-digit", minute: "2-digit" });
}
