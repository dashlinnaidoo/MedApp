"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { CASHIER, CLINICAL, FRONT_DESK, api, nice, setToken, type Me, type TaskSummary } from "@/lib/api";
import { useLive } from "@/lib/useLive";

// Lucide icon paths (ISC licence), drawn inline so the nav needs no icon package.
const ICONS: Record<string, string> = {
  today: "M8 2v4M16 2v4M3 10h18M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM8 14h.01M12 14h.01M16 14h.01",
  messages: "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z",
  tasks: "M9 11l3 3L22 4M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11",
  book: "M8 2v4M16 2v4M21 13V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h8M3 10h18M16 19h6M19 16v6",
  calendar: "M8 2v4M16 2v4M3 10h18M21 12V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h7M17 17l5 5M22 17l-5 5",
  patients: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75",
  results: "M9 2v6L4 18a2 2 0 0 0 1.8 3h12.4a2 2 0 0 0 1.8-3L15 8V2M8 2h8M7 15h10",
  billing: "M4 2v20l3-2 3 2 3-2 3 2 3-2 1 .7V2l-1 .7-3-2-3 2-3-2-3 2-3-2zM16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8M12 17.5v-11",
  claims: "M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M9 3h6v4H9zM9 14l2 2 4-4",
  staff: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z",
  waiting: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2",
  kiosk: "M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2M7 12h10",
};

function Icon({ name }: { name: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true"><path d={ICONS[name]} /></svg>
  );
}

const LINKS: { href: string; text: string; icon: string; roles: string[] }[] = [
  { href: "/reception", text: "Today", icon: "today", roles: FRONT_DESK },
  { href: "/tasks", text: "Tasks", icon: "tasks",
    roles: ["doctor", "receptionist", "nurse", "billing_admin", "practice_manager", "system_admin"] },
  { href: "/messages", text: "Messages", icon: "messages",
    roles: ["doctor", "receptionist", "nurse", "billing_admin", "practice_manager", "system_admin"] },
  { href: "/book", text: "Book a visit", icon: "book", roles: FRONT_DESK },
  { href: "/patients", text: "Patients", icon: "patients", roles: FRONT_DESK },
  { href: "/calendar", text: "My calendar", icon: "calendar", roles: ["doctor"] },
  { href: "/results", text: "Results", icon: "results", roles: [...CLINICAL, "system_admin"] },
  { href: "/billing", text: "Billing", icon: "billing", roles: CASHIER },
  { href: "/claims", text: "Claims", icon: "claims", roles: CASHIER },
  { href: "/waiting-times", text: "Waiting times", icon: "waiting", roles: ["practice_manager"] },
  { href: "/staff", text: "Practice and staff", icon: "staff", roles: ["practice_manager", "system_admin"] },
  { href: "/kiosk", text: "Check-in kiosk", icon: "kiosk", roles: FRONT_DESK },
];

export default function StaffNav({ me }: { me: Me | null }) {
  const router = useRouter();
  const path = usePathname();
  const role = me?.role;
  const [toDo, setToDo] = useState(0);
  const count = useCallback(() => {
    api<TaskSummary>("/tasks/summary").then((s) => setToDo(s.mine)).catch(() => {});
  }, []);
  useEffect(() => { if (me) count(); }, [me, count]);
  const [waiting, setWaiting] = useState(0);
  const countMessages = useCallback(() => {
    api<{ waiting: number }>("/conversations/summary").then((s) => setWaiting(s.waiting)).catch(() => {});
  }, []);
  useEffect(() => { if (me) countMessages(); }, [me, countMessages]);
  useLive((e) => {
    if (e.type === "tasks.changed") count();
    if (e.type === "conversations.changed") countMessages();
  }, !!me);
  return (
    <header className="top">
      <div className="brand"><i aria-hidden />MediFlow</div>
      <nav aria-label="Main" style={{ display: "contents" }}>
        {LINKS.filter((l) => !!role && l.roles.includes(role)).map((l) => (
          <Link key={l.href} className="nav" href={l.href}
            aria-current={path === l.href || (l.href !== "/reception" && path.startsWith(l.href)) ? "page" : undefined}>
            <Icon name={l.icon} />{l.text}
            {l.href === "/tasks" && toDo > 0 && <span className="count" aria-label={`${toDo} to do`}>{toDo}</span>}
            {l.href === "/messages" && waiting > 0 && <span className="count" aria-label={`${waiting} waiting for an answer`}>{waiting}</span>}
          </Link>
        ))}
      </nav>
      {me && (
        <div className="who">
          <strong>{me.full_name}</strong>
          <span>{nice(me.role)}</span><br />
          <Link href="/two-step">Sign-in security</Link>{" · "}
          <a href="#" onClick={(e) => { e.preventDefault(); setToken(null); router.push("/"); }}>Sign out</a>
        </div>
      )}
    </header>
  );
}
