import { useEffect, useState } from "react";
import { Text } from "react-native";
import { api } from "../api";
import { s } from "../ui";
import { placeWords, type WaitingNow } from "../visitFlow";

/** "You are number 2 in line. The wait is about 15 minutes." Kept up to date while the app is open. */
export default function MyPlace({ appointmentId, status, token }: { appointmentId: string; status: string; token: string }) {
  const [w, setW] = useState<WaitingNow | null>(null);
  useEffect(() => {
    let current = true;
    const load = () => api<WaitingNow[]>("/portal/waiting", {}, token)
      .then((r) => { if (current) setW(r.find((x) => x.appointment_id === appointmentId) ?? null); }).catch(() => {});
    load();
    const t = setInterval(load, 20_000);
    return () => { current = false; clearInterval(t); };
  }, [appointmentId, status, token]);
  if (!w || (status !== "checked_in" && status !== "ready_for_doctor")) return null;
  return <Text style={[s.ticketText, { fontSize: 19, lineHeight: 26, color: "#fff" }]}>{placeWords(w)}</Text>;
}
