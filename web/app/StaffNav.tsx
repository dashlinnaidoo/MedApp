"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { CASHIER, FRONT_DESK, label, setToken, type Me } from "@/lib/api";

export default function StaffNav({ me }: { me: Me | null }) {
  const router = useRouter();
  const role = me?.role;
  const can = (roles: string[]) => !!role && roles.includes(role);
  return (
    <header className="top">
      <strong>MediFlow Practice</strong>
      {can(FRONT_DESK) && <Link href="/reception">Today</Link>}
      {can(FRONT_DESK) && <Link href="/book">Book</Link>}
      {can(FRONT_DESK) && <Link href="/patients">Patients</Link>}
      {can(CASHIER) && <Link href="/billing">Billing</Link>}
      {can(["practice_manager", "system_admin"]) && <Link href="/staff">Staff</Link>}
      {can(FRONT_DESK) && <Link href="/kiosk">Kiosk</Link>}
      {me && <span className="muted-light">{me.full_name} · {label(me.role)}</span>}
      <a href="#" onClick={(e) => { e.preventDefault(); setToken(null); router.push("/"); }}>Sign out</a>
    </header>
  );
}
