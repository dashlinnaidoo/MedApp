"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { setToken } from "@/lib/api";

export default function StaffNav() {
  const router = useRouter();
  return (
    <header className="top">
      <strong>MediFlow Practice</strong>
      <Link href="/reception">Today</Link>
      <Link href="/patients/new">Register patient</Link>
      <Link href="/kiosk">Kiosk mode</Link>
      <a href="#" onClick={() => { setToken(null); router.push("/"); }}>Sign out</a>
    </header>
  );
}
