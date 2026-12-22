"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, formatTime, formatWhen, nice, type Activity, type Task } from "@/lib/api";
import { useLive } from "@/lib/useLive";

/** What is still to do for one visit and who has it, beside what already happened. */
export default function VisitTasks({ appointmentId }: { appointmentId: string }) {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [activity, setActivity] = useState<Activity[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [t, a] = await Promise.all([
        api<Task[]>(`/tasks?appointment_id=${appointmentId}`),
        api<Activity[]>(`/appointments/${appointmentId}/activity`),
      ]);
      setTasks(t); setActivity(a); setError("");
    } catch (e) { setError((e as Error).message); }
  }, [appointmentId]);
  useEffect(() => { load(); }, [load]);
  useLive(() => load());

  if (error) return <p className="alert" role="alert">{error}</p>;
  if (!tasks) return <p className="muted">Loading…</p>;
  return (
    <div className="visit-tasks">
      <div>
        <h3>Still to do</h3>
        {tasks.length === 0 && <p className="muted">Nothing is waiting for this visit.</p>}
        <ul className="history">
          {tasks.map((t) => (
            <li key={t.id}>
              <Link href={`/tasks?task=${t.id}`}>{t.title}</Link>
              <div className="muted">
                With {t.assigned_to_name || nice(t.assigned_role)}
                {t.due_at && `, due ${formatWhen(t.due_at)}`}{" "}
                {t.overdue && <span className="pill s-overdue">Overdue</span>}
              </div>
            </li>
          ))}
        </ul>
      </div>
      <div>
        <h3>What happened</h3>
        {activity.length === 0 && <p className="muted">Nothing recorded yet.</p>}
        <ul className="history">
          {activity.map((a, i) => (
            <li key={i}>{a.what}<div className="muted">{a.who}, {isToday(a.at) ? `today at ${formatTime(a.at)}` : formatWhen(a.at)}</div></li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function isToday(iso: string) {
  return formatWhen(iso).split(" at ")[0] === formatWhen(new Date().toISOString()).split(" at ")[0];
}
